"""Stable sentence/stage work identities and atomic result publication."""
from datetime import timedelta
import hashlib
import json
import math

from sqlalchemy import Engine, or_
from sqlmodel import Session, col, select

from core.work_context import LeaseLostError, write_session
from models.jobs import BackgroundJobRecord, utc_now
from models.providers import ProviderCallRecord
from models.texts import PracticeSentenceRecord, SentenceRecord, TextRecord

WORK_TYPES = {"prepare_text", "translate_original", "practice_translation", "draft_exercises", "translate_exercise", "publish_exercises", "dictionary_lookup", "metadata_lookup"}
WAIT_STATES = {"retry_at", "waiting_for_budget", "blocked_configuration", "needs_review", "unknown_outcome", "paused", "dead_letter"}


def revision(record: TextRecord) -> str:
    options = record.intake_options or {}
    return str(options.get("workflow_revision", "v1"))


def input_revision(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


class WorkflowRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def parent(session: Session, text_id: int | None, owner_id: str) -> TextRecord:
        row = session.exec(select(TextRecord).where(TextRecord.id == text_id, TextRecord.owner_id == owner_id).with_for_update()).first()
        if row is None:
            raise LeaseLostError("Text no longer exists")
        return row

    def add(self, session: Session, parent: TextRecord, kind: str, identity: str, payload: dict) -> BackgroundJobRecord:
        key = f"{revision(parent)}:{kind}:{identity}"
        existing = session.exec(select(BackgroundJobRecord).where(
            BackgroundJobRecord.text_id == parent.id, BackgroundJobRecord.owner_id == parent.owner_id,
            BackgroundJobRecord.work_key == key)).first()
        if existing:
            return existing
        paused = (parent.intake_options or {}).get("workflow_paused", False)
        row = BackgroundJobRecord(owner_id=parent.owner_id, text_id=parent.id, task_type=kind,
            work_key=key, payload={**payload, "revision": revision(parent)}, status="paused" if paused else "pending")
        session.add(row)
        return row

    def adopt(self, text_id: int, owner_id: str) -> None:
        """Explicit retry upgrades an old import without rewriting saved learning data."""
        from uuid import uuid4
        with write_session(self.engine, text_id) as session:
            parent = self.parent(session, text_id, owner_id)
            jobs = session.exec(select(BackgroundJobRecord).where(BackgroundJobRecord.text_id == text_id,
                BackgroundJobRecord.owner_id == owner_id)).all()
            if any(j.status == "leased" for j in jobs):
                raise ValueError("Wait for active processing before upgrading this import")
            for job in jobs:
                if job.status != "completed":
                    job.status = "superseded"
                    session.add(job)
            options: dict = dict(parent.intake_options or {"prepared": True, "metadata_done": True})
            options.update(durable_workflow=True, workflow_revision=uuid4().hex, workflow_paused=False)
            parent.intake_options = options
            parent.status, parent.enrichment_stage, parent.error_message = "processing", "queued", None
            session.add(parent)
            self.add(session, parent, "prepare_text", "preparation", {})
            session.commit()

    def schedule(self, text_id: int, owner_id: str) -> None:
        with write_session(self.engine, text_id) as session:
            parent = self.parent(session, text_id, owner_id)
            rows = session.exec(select(SentenceRecord).where(SentenceRecord.text_id == text_id, SentenceRecord.owner_id == owner_id)).all()
            for row in rows:
                if row.status != "processed":
                    self.add(session, parent, "translate_original", str(row.id), {"sentence_id": row.id,
                        "input_revision": input_revision(row.original_text, parent.language)})
            self.add(session, parent, "draft_exercises", "drafts", {"legacy_checkpoint": (parent.intake_options or {}).get("exercise_checkpoint")})
            self.add(session, parent, "dictionary_lookup", "dictionary", {})
            if not (parent.intake_options or {}).get("metadata_done"):
                self.add(session, parent, "metadata_lookup", "metadata", {})
            session.commit()

    def checked_parent(self, session: Session, job: BackgroundJobRecord) -> TextRecord:
        parent = self.parent(session, job.text_id, job.owner_id)
        if job.payload.get("revision", revision(parent)) != revision(parent):
            raise LeaseLostError("Input revision was superseded")
        return parent

    def save_original(self, job: BackgroundJobRecord, expected: SentenceRecord, language: str, result: dict) -> None:
        with write_session(self.engine, job.text_id) as session:
            parent = self.checked_parent(session, job)
            row = session.get(SentenceRecord, expected.id)
            if row is None or row.owner_id != job.owner_id or row.text_id != job.text_id:
                raise LeaseLostError("Sentence no longer exists")
            if (parent.language != language or row.original_text != expected.original_text or
                    row.translation != expected.translation or row.translation_hints != expected.translation_hints):
                raise LeaseLostError("Sentence changed before publication")
            row.translation = result["translation"]
            row.translation_hints = result.get("translation_hints", [])
            row.alignment_metadata = result.get("alignment_metadata")
            row.status = "processed"
            session.add(row)
            session.commit()

    def save_drafts(self, job: BackgroundJobRecord, drafts: list[str], saved: list[dict] | None = None) -> None:
        with write_session(self.engine, job.text_id) as session:
            parent = self.checked_parent(session, job)
            current = session.get(BackgroundJobRecord, job.id)
            assert current is not None
            current.payload = {**current.payload, "drafts": drafts}
            session.add(current)
            children = []
            for index, source in enumerate(drafts):
                child = self.add(session, parent, "translate_exercise", f"{job.id}:{index}",
                    {"draft_job_id": job.id, "index": index, "source": source,
                     "input_revision": input_revision(source, parent.language)})
                if saved and index < len(saved) and saved[index].get("sentence") == source:
                    child.payload = {**child.payload, "result": saved[index]}
                    child.status = "completed"
                    session.add(child)
                children.append(child)
            if children and all(c.payload.get("result") for c in children):
                self.add(session, parent, "publish_exercises", str(job.id), {"draft_job_id": job.id})
            # Publication polls no provider and is reactivated only after translations finish.
            if not drafts:
                self._publish(session, parent, [], f"{revision(parent)}:{job.id}")
            session.commit()

    def save_exercise(self, job: BackgroundJobRecord, result: dict) -> None:
        with write_session(self.engine, job.text_id) as session:
            parent = self.checked_parent(session, job)
            current = session.get(BackgroundJobRecord, job.id)
            assert current is not None
            current.payload = {**current.payload, "result": result}
            session.add(current)
            session.flush()
            siblings = session.exec(select(BackgroundJobRecord).where(
                BackgroundJobRecord.text_id == job.text_id, BackgroundJobRecord.owner_id == job.owner_id,
                BackgroundJobRecord.task_type == "translate_exercise")).all()
            siblings = [s for s in siblings if s.payload.get("draft_job_id") == job.payload["draft_job_id"]]
            if all(s.payload.get("result") for s in siblings):
                self.add(session, parent, "publish_exercises", str(job.payload["draft_job_id"]), {"draft_job_id": job.payload["draft_job_id"]})
            session.commit()

    @staticmethod
    def _publish(session: Session, parent: TextRecord, results: list[dict], generation: str) -> None:
        if (parent.intake_options or {}).get("published_exercise_generation") == generation:
            return
        from sqlalchemy import delete
        session.exec(delete(PracticeSentenceRecord).where(col(PracticeSentenceRecord.text_id) == parent.id, col(PracticeSentenceRecord.owner_id) == parent.owner_id))
        assert parent.id is not None
        for index, result in enumerate(results):
            session.add(PracticeSentenceRecord(text_id=parent.id, owner_id=parent.owner_id, sentence_index=index, **result))
        parent.optional_work = {**(parent.optional_work or {}), "exercises": {"status": "ready", "error": None}}
        parent.intake_options = {**(parent.intake_options or {}), "regenerate_practice": False, "published_exercise_generation": generation}
        session.add(parent)

    def publish(self, job: BackgroundJobRecord) -> None:
        with write_session(self.engine, job.text_id) as session:
            parent = self.checked_parent(session, job)
            rows = session.exec(select(BackgroundJobRecord).where(BackgroundJobRecord.text_id == job.text_id,
                BackgroundJobRecord.owner_id == job.owner_id, BackgroundJobRecord.task_type == "translate_exercise")).all()
            rows = sorted((r for r in rows if r.payload.get("draft_job_id") == job.payload["draft_job_id"]), key=lambda r: r.payload["index"])
            if not rows or not all(r.payload.get("result") for r in rows):
                raise ValueError("Exercise translations are not complete")
            self._publish(session, parent, [r.payload["result"] for r in rows], f"{revision(parent)}:{job.payload['draft_job_id']}")
            session.commit()

    def suspend(self, job_id: int, worker_id: str, decision) -> bool:
        # WorkLease is held by the caller: this transaction fences the transition too.
        with write_session(self.engine) as session:
            row = session.get(BackgroundJobRecord, job_id)
            if row is None or row.worker_id != worker_id or row.status != "leased":
                return False
            if decision.call_id:
                linked = session.exec(select(ProviderCallRecord.id).where(ProviderCallRecord.id == decision.call_id,
                    ProviderCallRecord.owner_id == row.owner_id)).first()
                if linked:
                    row.payload = {**row.payload, "replay_call_ids": list(set(row.payload.get("replay_call_ids", []) + [linked]))}
            unknown = session.exec(select(ProviderCallRecord.id).where(ProviderCallRecord.background_work_key == row.work_identity,
                ProviderCallRecord.owner_id == row.owner_id, col(ProviderCallRecord.status).in_(["unknown", "reserved"]))).first()
            if unknown:
                state, code, message, delay = "unknown_outcome", "uncertain_provider_request", "A provider request has an uncertain outcome. Review its log before authorizing replay; it may be billed twice.", None
            else:
                state, code, message, delay = decision.state, decision.code, decision.message, decision.wait_seconds
            transient = code == "transient_error"
            if not transient:
                row.attempt_count = max(0, row.attempt_count - 1)
            elif row.attempt_count >= row.max_retries:
                state, delay = "dead_letter", None
            else:
                delay = min(300, 2 ** row.attempt_count * 2)
            row.status, row.error_code, row.error_message = state, code, message
            if delay is not None and (not math.isfinite(delay) or delay < 0):
                delay = 60
            row.retry_at = utc_now() + timedelta(seconds=min(366 * 86400, max(1, delay))) if delay is not None else None
            parent = self.parent(session, row.text_id, row.owner_id)
            if (parent.intake_options or {}).get("workflow_paused") and state in {"retry_at", "waiting_for_budget"}:
                row.payload = {**row.payload, "paused_from": state}
                row.status = "paused"
            row.leased_until, row.worker_id = None, None
            row.updated_at = utc_now()
            session.add(row)
            # The fence is checked before clearing ownership, then transaction locks
            # prevent a claimant racing this transition. Disable the final own-lease check.
            from sqlalchemy import event
            # write_session exposes its validator via session.info for transitions.
            validator = session.info.get("lease_validator")
            if validator:
                event.remove(session, "before_commit", validator)
            session.commit()
            return True

    @staticmethod
    def project(parent: TextRecord, jobs: list[BackgroundJobRecord]) -> list[BackgroundJobRecord]:
        """Derive visible state from durable work, even after a crash before parent refresh."""
        jobs = [j for j in jobs if j.status not in {"superseded", "cancelled"}
                and j.payload.get("revision", revision(parent)) == revision(parent)]
        stages = [j for j in jobs if j.task_type in WORK_TYPES]
        runnable = [j for j in stages if j.status in {"pending", "leased"}]
        source = [j for j in stages if j.task_type in {"prepare_text", "translate_original", "practice_translation"}]
        blocked = next((j for j in source if j.status in WAIT_STATES), None)
        if (parent.intake_options or {}).get("workflow_paused"):
            parent.status, parent.enrichment_stage = "paused", "paused"
        elif runnable:
            current = next((j for j in runnable if j.status == "leased"), runnable[0])
            stage = "translating" if current.task_type in {"translate_original", "practice_translation"} else "generating_practice" if current.task_type in {"draft_exercises", "translate_exercise", "publish_exercises"} else "queued"
            parent.status, parent.enrichment_stage = "processing", stage
        elif blocked:
            parent.status = "failed" if blocked.status == "dead_letter" else blocked.status
            parent.enrichment_stage = parent.status
        else:
            parent.status, parent.enrichment_stage = "processed", "completed"
        parent.error_message = blocked.error_message if blocked else None
        for kind, tasks in [("exercises", {"draft_exercises", "translate_exercise", "publish_exercises"}), ("dictionary", {"dictionary_lookup"})]:
            subset = [j for j in stages if j.task_type in tasks]
            problem = next((j for j in subset if j.status in WAIT_STATES), None)
            if problem:
                parent.optional_work = {**(parent.optional_work or {}), kind: {"status": "failed", "error": problem.error_message or "Optional work is paused."}}
            elif any(j.status in {"pending", "leased"} for j in subset):
                parent.optional_work = {**(parent.optional_work or {}), kind: {"status": "pending", "error": None}}
        return jobs

    def refresh(self, text_id: int, owner_id: str) -> None:
        with write_session(self.engine, text_id) as session:
            parent = session.exec(select(TextRecord).where(TextRecord.id == text_id, TextRecord.owner_id == owner_id).with_for_update()).first()
            if parent is None or not (parent.intake_options or {}).get("durable_workflow"):
                return
            jobs = list(session.exec(select(BackgroundJobRecord).where(BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id)).all())
            self.project(parent, jobs)
            session.add(parent)
            session.commit()

    def control(self, text_id: int, owner_id: str, action: str, job_id: int | None = None, acknowledge: bool = False) -> None:
        with write_session(self.engine, text_id) as session:
            parent = self.parent(session, text_id, owner_id)
            jobs = session.exec(select(BackgroundJobRecord).where(BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id)).all()
            jobs = [j for j in jobs if j.status not in {"superseded", "cancelled"} and j.payload.get("revision", revision(parent)) == revision(parent)]
            if action in {"pause", "resume"}:
                parent.intake_options = {**(parent.intake_options or {}), "workflow_paused": action == "pause"}
                session.add(parent)
                for job in jobs:
                    if action == "pause" and job.status in {"pending", "retry_at", "waiting_for_budget"}:
                        job.payload = {**job.payload, "paused_from": job.status}
                        job.status = "paused"
                    elif action == "resume" and job.status == "paused":
                        job.status = job.payload.get("paused_from", "pending")
                    session.add(job)
            elif action == "prioritize":
                job = next((j for j in jobs if j.id == job_id and j.task_type in {"translate_original", "practice_translation"}), None)
                if job is None:
                    raise ValueError("Translation work item not found")
                if job.status == "pending" and not (parent.intake_options or {}).get("workflow_paused"):
                    for other in jobs:
                        if other.task_type == "practice_translation" and other.status == "pending":
                            other.task_type = "translate_original"
                            session.add(other)
                    job.task_type = "practice_translation"
                    session.add(job)
            elif action == "retry":
                job = next((j for j in jobs if j.id == job_id and j.task_type in WORK_TYPES | {"practice_hints", "background_hints"} and j.payload.get("revision", revision(parent)) == revision(parent)), None)
                if job is None:
                    raise ValueError("Work item not found")
                if job.status in {"completed", "pending", "leased"}:
                    return
                unknown = session.exec(select(ProviderCallRecord).where(or_(col(ProviderCallRecord.background_work_key) == job.work_identity, col(ProviderCallRecord.id).in_(job.payload.get("replay_call_ids", []))),
                    ProviderCallRecord.owner_id == owner_id, col(ProviderCallRecord.status).in_(["reserved", "unknown", "succeeded"]))).all()
                ambiguous = [c for c in unknown if c.status in {"unknown", "reserved"}]
                if ambiguous or job.status == "unknown_outcome":
                    if not acknowledge:
                        raise ValueError("Replay requires explicit acknowledgement of possible duplicate billing")
                    for call in ambiguous:
                        if call.status == "reserved" and utc_now().timestamp() - call.created_at < 60:
                            raise ValueError("The provider request may still be running; wait before reconciliation")
                        call.status = "replay_authorized"  # Keep conservative token/character/cost accounting.
                        session.add(call)
                for call in unknown:
                    if call.status == "succeeded":
                        call.status = "replay_authorized_succeeded"
                        session.add(call)
                job.status = "paused" if (parent.intake_options or {}).get("workflow_paused") else "pending"
                job.retry_at = job.leased_until = None
                job.worker_id = job.error_message = job.error_code = None
                job.attempt_count = 0
                session.add(job)
            else:
                raise ValueError("Unsupported workflow action")
            session.commit()
        self.refresh(text_id, owner_id)
