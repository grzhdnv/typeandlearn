import json
import unittest
from unittest.mock import AsyncMock

import httpx
from pydantic import SecretStr

from schemas.optional_hints import LinkedGroupHints
from services.hint_validation import bind_group_hints
from services.jev_hints import JevHintReviewer


def draft(*pairs):
    return LinkedGroupHints.model_validate({"translation_hints": [
        {"word_indices": [index], "hint": gloss, "mode": "unit", "english_spans": []}
        for index, gloss in pairs]})


class JevHintTests(unittest.IsolatedAsyncioTestCase):
    source = "Der Hund schläft"
    translation = "The dog sleeps"

    def reviewer(self, *batches):
        responses = iter(batches)
        def handle(request):
            self.assertEqual(request.url.host, "api.typesafe.ai")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture")
            questions = json.loads(request.content)["questions"]
            answers = next(responses)
            self.assertEqual(set(questions), {prefix + str(i) for i in answers for prefix in ("group_", "adequacy_group_")})
            response = {}
            for i, (choice, confidence) in answers.items():
                response[f"group_{i}"] = {"type": "choice", "choice": choice, "confidence": confidence}
                response[f"adequacy_group_{i}"] = {"type": "noul", "noul": confidence if choice == "adequate" else .1}
            return httpx.Response(200, json={"answers": response})
        return JevHintReviewer(SecretStr("fixture"), 0.5, transport=httpx.MockTransport(handle))

    async def run_review(self, reviewer, regenerate):
        original = draft((0, "the"), (1, "dog"), (2, "runs"))
        return await reviewer.review_and_repair(self.source, self.translation, "German", "reader",
            bind_group_hints(self.source, original), original, regenerate)

    async def test_regenerates_only_failed_group_then_checks_replacement(self):
        reviewer = self.reviewer({0: ("adequate", .9), 1: ("adequate", .8), 2: ("meaning", .9)}, {2: ("adequate", .9)})
        generate = AsyncMock(return_value=draft((2, "sleeps")))
        hints = await self.run_review(reviewer, generate)
        self.assertEqual([h.hint for h in hints], ["the", "dog", "sleeps"])
        assert generate.await_args is not None
        fixed, rejected, feedback = generate.await_args.args
        self.assertEqual([g.word_indices for g in fixed], [[0], [1]])
        self.assertEqual([g.word_indices for g in rejected], [[2]])
        self.assertIn("lexical", feedback[2])

    async def test_uncertainty_then_rejection_withholds_only_failed_hint(self):
        reviewer = self.reviewer({0: ("adequate", .9), 1: ("source", .9), 2: ("adequate", .2)}, {2: ("meaning", .9)})
        generate = AsyncMock(return_value=draft((2, "jumps")))
        hints = await self.run_review(reviewer, generate)
        self.assertEqual([(h.hint, h.review_kind) for h in hints], [("the", None), ("", "source"), ("", "hint")])
        generate.assert_awaited_once()

    async def test_review_failure_does_not_publish_unreviewed_output(self):
        reviewer = JevHintReviewer(SecretStr("fixture"), .5,
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"answers": {}})))
        generate = AsyncMock()
        with self.assertRaisesRegex(ValueError, "group IDs"):
            await self.run_review(reviewer, generate)
        generate.assert_not_awaited()

    async def test_all_adequate_has_no_repair(self):
        generate = AsyncMock()
        await self.run_review(self.reviewer({i: ("adequate", .99) for i in range(3)}), generate)
        generate.assert_not_awaited()

    async def test_malformed_revision_keeps_accepted_groups(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        reviewer = self.reviewer({0: ("adequate", .9), 1: ("adequate", .9), 2: ("meaning", .9)})
        hints = await self.run_review(reviewer, AsyncMock(side_effect=UnexpectedModelBehavior("invalid revision")))
        self.assertEqual([h.hint for h in hints], ["the", "dog", ""])
        self.assertEqual(hints[-1].review_kind, "hint")

    async def test_denied_key_uses_existing_configuration_error_path(self):
        from pydantic_ai.exceptions import ModelHTTPError
        from services.work_policy import classify_work_error
        reviewer = JevHintReviewer(SecretStr("fixture"), .5,
            transport=httpx.MockTransport(lambda _: httpx.Response(401)))
        with self.assertRaises(ModelHTTPError) as caught:
            await self.run_review(reviewer, AsyncMock())
        self.assertEqual(classify_work_error(caught.exception).state, "blocked_configuration")

    async def test_jev_usage_is_reconciled_in_daily_owner_allowance_and_blocks_over_budget(self):
        import tempfile
        from unittest import mock
        from fastapi.testclient import TestClient
        import sqlmodel
        from sqlmodel import Session, select

        from api.routes import llm_logs as llm_logs_route
        from app import create_app
        from core.settings import Settings
        from models.llm_logs import LlmLogRecord
        from models.providers import ProviderCallRecord
        from repositories.llm_log_repository import LlmLogRepository
        from services.provider_governor import ProviderBudgetExceeded, ProviderGovernor

        with tempfile.TemporaryDirectory() as directory:
            engine = sqlmodel.create_engine(
                f"sqlite:///{directory}/jev_budget.sqlite",
                connect_args={"check_same_thread": False},
            )
            sqlmodel.SQLModel.metadata.create_all(engine)
            try:
                cfg = Settings(daily_token_limit=10_000, embedded_worker_enabled=False)
                governor = ProviderGovernor(engine, cfg)
                audit = LlmLogRepository(engine)

                batches = iter([
                    ({0: ("adequate", .9), 1: ("adequate", .8), 2: ("meaning", .9)}, {"input_tokens": 120, "output_tokens": 30}),
                    ({2: ("adequate", .9)}, {"input_tokens": 60, "output_tokens": 15}),
                ])
                dispatched = 0

                def handle(request):
                    nonlocal dispatched
                    dispatched += 1
                    answers, usage = next(batches)
                    response = {}
                    for i, (choice, confidence) in answers.items():
                        response[f"group_{i}"] = {"type": "choice", "choice": choice, "confidence": confidence}
                        response[f"adequacy_group_{i}"] = {"type": "noul", "noul": confidence if choice == "adequate" else .1}
                    return httpx.Response(200, json={"answers": response, "usage": usage})

                reviewer = JevHintReviewer(
                    SecretStr("fixture"), 0.5,
                    audit=audit, governor=governor,
                    transport=httpx.MockTransport(handle),
                )
                generate = AsyncMock(return_value=draft((2, "sleeps")))
                hints = await self.run_review(reviewer, generate)
                self.assertEqual([h.hint for h in hints], ["the", "dog", "sleeps"])
                self.assertEqual(dispatched, 2)

                with mock.patch.object(llm_logs_route, "engine", engine):
                    with TestClient(create_app(custom_settings=cfg)) as client:
                        headers = {"X-Owner-Id": "reader"}
                        usage_data = client.get("/llm-logs/usage", headers=headers).json()
                        logs_data = client.get("/llm-logs", headers=headers).json()

                # Initial review (150) + replacement review (75) = 225 tokens recorded in both endpoints.
                self.assertEqual(usage_data["used"], 225)
                self.assertEqual(usage_data["pending"], 0)
                self.assertEqual(logs_data["total"], 2)
                self.assertEqual(sum(item["total_tokens"] for item in logs_data["items"]), 225)
                self.assertTrue(all(item["provider_call_id"] for item in logs_data["items"]))

                # Lower budget below next request's reservation: must block BEFORE HTTP dispatch.
                cfg.daily_token_limit = 250
                before_calls = dispatched
                with self.assertRaises(ProviderBudgetExceeded) as caught:
                    await self.run_review(reviewer, AsyncMock())
                self.assertEqual(caught.exception.details.get("code"), "daily_token_limit")
                self.assertEqual(dispatched, before_calls)

                with Session(engine) as session:
                    logs = session.exec(select(LlmLogRecord)).all()
                    self.assertEqual(len(logs), 3)
                    self.assertEqual(sum(log.status == "blocked" for log in logs), 1)
                    calls = session.exec(select(ProviderCallRecord)).all()
                    self.assertEqual(len(calls), 2)
            finally:
                engine.dispose()

    async def test_jev_uncertain_outcome_retains_pending_reservation(self):
        import tempfile
        import sqlmodel
        from sqlmodel import Session, select

        from core.settings import Settings
        from models.providers import ProviderCallRecord
        from repositories.llm_log_repository import LlmLogRepository
        from services.provider_governor import ProviderGovernor

        with tempfile.TemporaryDirectory() as directory:
            engine = sqlmodel.create_engine(
                f"sqlite:///{directory}/jev_uncertain.sqlite",
                connect_args={"check_same_thread": False},
            )
            sqlmodel.SQLModel.metadata.create_all(engine)
            try:
                cfg = Settings(daily_token_limit=10_000, embedded_worker_enabled=False)
                governor = ProviderGovernor(engine, cfg)
                audit = LlmLogRepository(engine)

                def fail_transport(_):
                    raise httpx.ReadTimeout("timed out")

                reviewer = JevHintReviewer(
                    SecretStr("fixture"), 0.5,
                    audit=audit, governor=governor,
                    transport=httpx.MockTransport(fail_transport),
                )
                with self.assertRaises(httpx.ReadTimeout):
                    await self.run_review(reviewer, AsyncMock())

                with Session(engine) as session:
                    call = session.exec(select(ProviderCallRecord)).one()
                    self.assertEqual(call.provider, "typesafe")
                    self.assertEqual(call.status, "unknown")
                    self.assertGreater(call.tokens, 0)
            finally:
                engine.dispose()

    async def test_heartbeat_during_same_attempt_does_not_block_jev_review(self):
        import tempfile
        import time
        import sqlmodel
        from sqlmodel import Session

        from core.settings import Settings
        from core.work_context import WorkLease, defer_capacity, work_lease
        from models.texts import TextRecord
        from repositories.job_repository import JobRepository
        from repositories.llm_log_repository import LlmLogRepository
        from services.provider_governor import ProviderBudgetExceeded, ProviderGovernor

        with tempfile.TemporaryDirectory() as directory:
            engine = sqlmodel.create_engine(
                f"sqlite:///{directory}/jev_heartbeat.sqlite",
                connect_args={"check_same_thread": False},
            )
            sqlmodel.SQLModel.metadata.create_all(engine)
            try:
                cfg = Settings(daily_token_limit=50_000, embedded_worker_enabled=False)
                governor = ProviderGovernor(engine, cfg)
                audit = LlmLogRepository(engine)
                job_repo = JobRepository(engine)

                with Session(engine) as session:
                    text = TextRecord(owner_id="reader", title="Heartbeat test", language="German")
                    session.add(text)
                    session.flush()
                    assert text.id is not None
                    job_repo.enqueue(session, "reader", "practice_hints", {}, text_id=text.id)
                    session.commit()
                    text_id = text.id

                worker_1 = "worker-1"
                job = job_repo.claim_next_job(worker_1, lease_duration_seconds=60)
                assert job is not None and job.id is not None
                job_id = job.id

                lease_token = work_lease.set(WorkLease(job_id, worker_1, "reader", text_id, job.work_identity))
                defer_token = defer_capacity.set(True)
                try:
                    # 1. Generator call succeeds in current attempt.
                    gen_call = governor.reserve("openrouter", "vendor/model:free", "reader", "hint_groups", 50, 50, 50)
                    governor.finish(gen_call, 200, {"usage": {"prompt_tokens": 20, "completion_tokens": 10}})

                    # 2. Heartbeat advances job.updated_at while same attempt is still active.
                    time.sleep(0.02)
                    self.assertTrue(job_repo.heartbeat(job_id, worker_1, extend_seconds=60))

                    # 3. Initial review + heartbeat + replacement review all succeed in same attempt.
                    batches = iter([
                        ({0: ("adequate", .9), 1: ("adequate", .8), 2: ("meaning", .9)}, {"input_tokens": 80, "output_tokens": 20}),
                        ({2: ("adequate", .9)}, {"input_tokens": 40, "output_tokens": 10}),
                    ])
                    dispatched = 0

                    def handle(request):
                        nonlocal dispatched
                        dispatched += 1
                        answers, usage = next(batches)
                        response = {}
                        for i, (choice, confidence) in answers.items():
                            response[f"group_{i}"] = {"type": "choice", "choice": choice, "confidence": confidence}
                            response[f"adequacy_group_{i}"] = {"type": "noul", "noul": confidence if choice == "adequate" else .1}
                        return httpx.Response(200, json={"answers": response, "usage": usage})

                    async def regenerate_after_heartbeat(fixed, rejected, feedback):
                        time.sleep(0.02)
                        self.assertTrue(job_repo.heartbeat(job_id, worker_1, extend_seconds=60))
                        return draft((2, "sleeps"))

                    reviewer = JevHintReviewer(
                        SecretStr("fixture"), 0.5,
                        audit=audit, governor=governor,
                        transport=httpx.MockTransport(handle),
                    )
                    hints = await self.run_review(reviewer, regenerate_after_heartbeat)
                    self.assertEqual([h.hint for h in hints], ["the", "dog", "sleeps"])
                    self.assertEqual(dispatched, 2)
                finally:
                    defer_capacity.reset(defer_token)
                    work_lease.reset(lease_token)

                # 4. A genuinely new attempt after lease expiry must still be blocked against duplicate billing.
                self.assertTrue(job_repo.fail(job.id, worker_1, "simulated crash", backoff_base_seconds=0))
                time.sleep(0.02)
                worker_2 = "worker-2"
                job_2 = job_repo.claim_next_job(worker_2, lease_duration_seconds=60)
                assert job_2 is not None and job_2.id is not None

                lease_token_2 = work_lease.set(WorkLease(job_2.id, worker_2, "reader", text_id, job_2.work_identity))
                defer_token_2 = defer_capacity.set(True)
                try:
                    with self.assertRaises(ProviderBudgetExceeded) as caught:
                        governor.reserve("typesafe", "jev-1.14.0", "reader", "hint_adequacy", 50, 50, 50)
                    self.assertEqual(caught.exception.details.get("code"), "uncertain_provider_request")
                finally:
                    defer_capacity.reset(defer_token_2)
                    work_lease.reset(lease_token_2)
            finally:
                engine.dispose()

    async def test_usage_endpoint_matches_governor_after_timeout_and_retry_approval(self):
        import tempfile
        from unittest import mock
        from fastapi.testclient import TestClient
        import sqlmodel
        from sqlmodel import Session, select

        from api.routes import llm_logs as llm_logs_route
        from app import create_app
        from core.settings import Settings
        from core.work_context import WorkLease, defer_capacity, work_lease
        from models.providers import ProviderCallRecord
        from models.texts import TextRecord
        from repositories.job_repository import JobRepository
        from repositories.llm_log_repository import LlmLogRepository
        from repositories.workflow_repository import WorkflowRepository
        from services.provider_governor import ProviderBudgetExceeded, ProviderGovernor
        from services.work_policy import classify_work_error

        with tempfile.TemporaryDirectory() as directory:
            engine = sqlmodel.create_engine(
                f"sqlite:///{directory}/jev_retry_usage.sqlite",
                connect_args={"check_same_thread": False},
            )
            sqlmodel.SQLModel.metadata.create_all(engine)
            try:
                cfg = Settings(daily_token_limit=2000, embedded_worker_enabled=False)
                governor = ProviderGovernor(engine, cfg)
                audit = LlmLogRepository(engine)
                job_repo = JobRepository(engine)
                workflow_repo = WorkflowRepository(engine)

                with Session(engine) as session:
                    text = TextRecord(
                        owner_id="reader", title="Timeout retry test", language="German",
                        intake_options={"durable_workflow": True, "workflow_revision": "rev1"},
                    )
                    session.add(text)
                    session.flush()
                    assert text.id is not None
                    job_repo.enqueue(session, "reader", "practice_hints", {"revision": "rev1"}, text_id=text.id)
                    session.commit()
                    text_id = text.id

                worker_id = "worker-timeout"
                job = job_repo.claim_next_job(worker_id, lease_duration_seconds=60)
                assert job is not None and job.id is not None

                lease_token = work_lease.set(WorkLease(job.id, worker_id, "reader", text_id, job.work_identity))
                defer_token = defer_capacity.set(True)
                try:
                    reviewer = JevHintReviewer(
                        SecretStr("fixture"), 0.5,
                        audit=audit, governor=governor,
                        transport=httpx.MockTransport(lambda _: (_ for _ in ()).throw(httpx.ReadTimeout("timeout"))),
                    )
                    with self.assertRaises(httpx.ReadTimeout) as caught:
                        await self.run_review(reviewer, AsyncMock())
                    self.assertTrue(workflow_repo.suspend(job.id, worker_id, classify_work_error(caught.exception)))
                finally:
                    defer_capacity.reset(defer_token)
                    work_lease.reset(lease_token)

                with Session(engine) as session:
                    call = session.exec(select(ProviderCallRecord)).one()
                    reserved_tokens = call.tokens
                    self.assertEqual(call.status, "unknown")
                    self.assertGreater(reserved_tokens, 1000)

                with mock.patch.object(llm_logs_route, "engine", engine):
                    with TestClient(create_app(custom_settings=cfg)) as client:
                        headers = {"X-Owner-Id": "reader"}
                        before_retry = client.get("/llm-logs/usage", headers=headers).json()
                        self.assertEqual(before_retry["pending"], reserved_tokens)
                        self.assertEqual(before_retry["remaining"], 2000 - reserved_tokens)

                        # Explicitly authorize replay via workflow control.
                        workflow_repo.control(text_id, "reader", "retry", job.id, acknowledge=True)

                        after_retry = client.get("/llm-logs/usage", headers=headers).json()
                        self.assertEqual(after_retry["pending"], reserved_tokens)
                        self.assertEqual(after_retry["remaining"], 2000 - reserved_tokens)

                # Governor must agree and block another reservation of the same size.
                with self.assertRaises(ProviderBudgetExceeded) as budget_err:
                    governor.reserve("typesafe", "jev-1.14.0", "reader", "hint_adequacy", reserved_tokens, reserved_tokens, 0)
                self.assertEqual(budget_err.exception.details.get("code"), "daily_token_limit")
            finally:
                engine.dispose()

    async def test_lease_expiry_and_reclamation_prevent_stale_jev_dispatch_and_stranded_reservation(self):
        from datetime import timedelta
        import tempfile
        import sqlmodel
        from sqlmodel import Session, select

        from core.llm_context import llm_check_active
        from core.settings import Settings
        from core.work_context import LeaseLostError, WorkLease, defer_capacity, work_lease
        from models.jobs import BackgroundJobRecord, utc_now
        from models.llm_logs import LlmLogRecord
        from models.providers import ProviderCallRecord
        from models.texts import TextRecord
        from repositories.job_repository import JobRepository
        from repositories.llm_log_repository import LlmLogRepository
        from services.provider_governor import ProviderGovernor

        with tempfile.TemporaryDirectory() as directory:
            engine = sqlmodel.create_engine(
                f"sqlite:///{directory}/jev_lease_loss.sqlite",
                connect_args={"check_same_thread": False},
            )
            sqlmodel.SQLModel.metadata.create_all(engine)
            try:
                cfg = Settings(daily_token_limit=50_000, embedded_worker_enabled=False)
                governor = ProviderGovernor(engine, cfg)
                job_repo = JobRepository(engine)

                def setup_job(title: str) -> tuple[int, int, str]:
                    with Session(engine) as session:
                        text = TextRecord(owner_id="reader", title=title, language="German")
                        session.add(text)
                        session.flush()
                        assert text.id is not None
                        job_repo.enqueue(session, "reader", "practice_hints", {}, text_id=text.id)
                        session.commit()
                        text_id = text.id
                    claimed = job_repo.claim_next_job("worker-a", lease_duration_seconds=60)
                    assert claimed is not None and claimed.id is not None
                    return text_id, claimed.id, claimed.work_identity

                def expire_lease(jid: int) -> None:
                    with Session(engine) as session:
                        row = session.get(BackgroundJobRecord, jid)
                        assert row is not None
                        row.leased_until = utc_now() - timedelta(seconds=1)
                        session.add(row)
                        session.commit()

                # Window 1: lease expires during audit.start(), before governor.reserve(), with NO replacement worker.
                text_id_1, job_id_1, work_id_1 = setup_job("Expire before reserve")
                dispatched_1 = 0

                class ExpireOnStartAudit(LlmLogRepository):
                    def start(self, owner, task, provider, model, body):
                        log_id = super().start(owner, task, provider, model, body)
                        expire_lease(job_id_1)
                        return log_id

                def check_owner_1():
                    if not job_repo.owns_lease(job_id_1, "worker-a"):
                        raise LeaseLostError("Lost lease")

                def count_dispatch_1(_):
                    nonlocal dispatched_1
                    dispatched_1 += 1
                    return httpx.Response(200, json={"answers": {}})

                t1 = work_lease.set(WorkLease(job_id_1, "worker-a", "reader", text_id_1, work_id_1))
                d1 = defer_capacity.set(True)
                c1 = llm_check_active.set(check_owner_1)
                try:
                    reviewer_1 = JevHintReviewer(
                        SecretStr("fixture"), 0.5,
                        audit=ExpireOnStartAudit(engine), governor=governor,
                        transport=httpx.MockTransport(count_dispatch_1),
                    )
                    with self.assertRaises(LeaseLostError):
                        await self.run_review(reviewer_1, AsyncMock())
                finally:
                    llm_check_active.reset(c1)
                    defer_capacity.reset(d1)
                    work_lease.reset(t1)

                self.assertEqual(dispatched_1, 0)
                with Session(engine) as session:
                    self.assertEqual(session.exec(select(ProviderCallRecord)).all(), [])
                    log_1 = session.exec(select(LlmLogRecord)).one()
                    self.assertEqual(log_1.status, "blocked")
                    self.assertEqual(log_1.error_type, "LeaseLostError")

                # Window 2: another worker reclaims the job during audit.attach_call(), AFTER reservation, BEFORE HTTP dispatch.
                text_id_2, job_id_2, work_id_2 = setup_job("Reclaim before dispatch")
                dispatched_2 = 0

                class ReclaimOnAttachAudit(LlmLogRepository):
                    def attach_call(self, log_id, call_id):
                        super().attach_call(log_id, call_id)
                        expire_lease(job_id_2)
                        reclaimed = job_repo.claim_next_job("worker-b", lease_duration_seconds=60)
                        assert reclaimed is not None and reclaimed.id == job_id_2

                def check_owner_2():
                    if not job_repo.owns_lease(job_id_2, "worker-a"):
                        raise LeaseLostError("Lost lease")

                def count_dispatch_2(_):
                    nonlocal dispatched_2
                    dispatched_2 += 1
                    return httpx.Response(200, json={"answers": {}})

                t2 = work_lease.set(WorkLease(job_id_2, "worker-a", "reader", text_id_2, work_id_2))
                d2 = defer_capacity.set(True)
                c2 = llm_check_active.set(check_owner_2)
                try:
                    reviewer_2 = JevHintReviewer(
                        SecretStr("fixture"), 0.5,
                        audit=ReclaimOnAttachAudit(engine), governor=governor,
                        transport=httpx.MockTransport(count_dispatch_2),
                    )
                    with self.assertRaises(LeaseLostError):
                        await self.run_review(reviewer_2, AsyncMock())
                finally:
                    llm_check_active.reset(c2)
                    defer_capacity.reset(d2)
                    work_lease.reset(t2)

                self.assertEqual(dispatched_2, 0)
                with Session(engine) as session:
                    call = session.exec(select(ProviderCallRecord)).one()
                    self.assertEqual(call.status, "cancelled")
                    self.assertEqual(call.tokens, 0)
                    logs = session.exec(select(LlmLogRecord)).all()
                    self.assertEqual(len(logs), 2)
                    self.assertTrue(all(log.status == "blocked" and log.error_type == "LeaseLostError" for log in logs))
            finally:
                engine.dispose()
