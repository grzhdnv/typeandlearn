"""Production workflow through real HTTP routes, SQLite queue and restarted workers."""
from datetime import timedelta
from typing import cast
from unittest import mock
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

import httpx
from sqlalchemy import Engine
from sqlmodel import Session
import test_text_api as fixtures

from core.work_context import LeaseLostError, WorkLease, work_lease, write_session, defer_capacity
from models.jobs import BackgroundJobRecord, utc_now
from models.providers import ProviderCallRecord
from models.texts import TextRecord, PracticeSentenceRecord, SentenceRecord, WordFrequencyRecord
from repositories.cache_repository import CacheRepository
from repositories.text_repository import TextRepository
from repositories.workflow_repository import WorkflowRepository
from schemas.quality import PracticeDrafts
from schemas.texts import HintGroup, SentenceTranslation
from services.azure_alignment import TranslationNeedsReview
from services.hint_validation import source_tokens
from services.provider_governor import ProviderBudgetExceeded, QuotaUnavailable, ProviderGovernor
from worker import Worker


class DurableWorkflowTests(unittest.TestCase):
    engine: Engine
    client: fixtures.testclient.TestClient
    llm: mock.Mock
    dictionary: mock.Mock
    worker: Worker
    job_repo: fixtures.job_repository.JobRepository

    def setUp(self):
        fixtures.TextApiTests.setUp(cast(fixtures.TextApiTests, self))
        self.service = fixtures.texts.text_service
        self.service.durable_workflow = True
        self.llm.draft_practice_sentences_async = mock.AsyncMock(return_value=PracticeDrafts.model_validate({
            "sentences": [{"sentence": f"Das ist Übung Nummer {i}."} for i in range(5)]}))
        self.llm.translate_text_async = mock.AsyncMock(return_value=SentenceTranslation(translation="A saved English result.", translation_hints=[]))
        self.llm.generate_hints_async = mock.AsyncMock(side_effect=lambda source, *_: [HintGroup(words=source_tokens(source), hint="saved meaning")])
        self.repo = TextRepository(self.engine)
        self.work = WorkflowRepository(self.engine)

    def upload(self, source="Der Hund läuft. Die Katze schläft."):
        result = self.client.post("/texts", json={"text": source, "language": "German", "title": "Fixture",
            "author": "Tester", "difficulty_level": "A1", "category": "Fiction"})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()["id"]

    def data(self, ident):
        return self.client.get(f"/texts/{ident}").json()["data"]

    def drain(self, worker=None):
        worker = worker or self.worker
        for _ in range(300):
            if not worker.process_one_job():
                return
        self.fail("Worker did not become idle")

    def jobs(self, ident, kind=None):
        return [j for j in self.job_repo.load_jobs_by_text(ident, "owner_local_default") if kind is None or j.task_type == kind]

    def control(self, ident, **payload):
        return self.client.post(f"/texts/{ident}/workflow", json=payload)

    def test_prepare_schedules_stable_work_and_restart_only_finishes_pending_steps(self):
        ident = self.upload()
        self.worker.process_one_job()  # Preparation commits source practice first.
        self.assertEqual(len(self.jobs(ident, "translate_original")), 2)
        self.assertEqual(self.data(ident)["readiness"]["source"], "ready")
        self.llm.translate_text_async.assert_not_awaited()
        self.work.schedule(ident, "owner_local_default")
        self.assertEqual(len(self.jobs(ident, "translate_original")), 2)
        self.worker.process_one_job()  # First sentence is now durable.
        calls = self.llm.translate_text_async.await_count
        replacement = Worker(self.job_repo, self.service, worker_id="restarted")
        self.drain(replacement)
        self.assertEqual(self.llm.translate_text_async.await_count, calls + 6)
        self.assertEqual(self.llm.draft_practice_sentences_async.await_count, 1)
        self.assertEqual(self.data(ident)["readiness"]["translations"], "ready")
        self.assertEqual(len(self.data(ident)["practice_sentences"]), 5)
        self.assertTrue(all(j.status == "completed" for j in self.jobs(ident)))

    def test_one_review_sentence_leaves_successful_siblings_and_exercises_usable(self):
        async def translate(**kw):
            if kw["target_sentence"] == "Die Katze schläft.":
                raise TranslationNeedsReview("Review this translation")
            return SentenceTranslation(translation="Saved English.", translation_hints=[])
        self.llm.translate_text_async.side_effect = translate
        ident = self.upload()
        self.drain()
        data = self.data(ident)
        self.assertEqual(data["status"], "needs_review")
        self.assertEqual(data["readiness"]["translations"], "partial")
        self.assertEqual(len(data["practice_sentences"]), 5)
        blocked = next(j for j in self.jobs(ident) if j.status == "needs_review")
        self.assertEqual(blocked.attempt_count, 0)
        calls = self.llm.translate_text_async.await_count
        self.client.post(f"/texts/{ident}/retry")
        self.drain()
        self.assertEqual(self.llm.translate_text_async.await_count, calls)
        self.llm.translate_text_async.side_effect = None
        self.assertEqual(self.control(ident, action="retry", job_id=blocked.id).status_code, 200)
        self.drain()
        self.assertEqual(self.llm.translate_text_async.await_count, calls + 1)

    def test_cooldown_releases_lease_and_preserves_retry_budget(self):
        self.llm.translate_text_async.side_effect = QuotaUnavailable(120)
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        self.worker.process_one_job()
        job = self.jobs(ident, "translate_original")[0]
        self.assertEqual((job.status, job.attempt_count, job.worker_id), ("retry_at", 0, None))
        self.assertIsNotNone(job.retry_at)
        self.assertIsNone(job.leased_until)
        self.llm.translate_text_async.side_effect = None
        self.drain()  # Other independent work can finish while this one waits.
        with Session(self.engine) as session:
            row = session.get(BackgroundJobRecord, job.id)
            assert row is not None
            row.retry_at = utc_now() - timedelta(seconds=1)
            session.add(row)
            session.commit()
        self.drain(Worker(self.job_repo, self.service, worker_id="after-cooldown"))
        self.assertEqual(self.jobs(ident, "translate_original")[0].status, "completed")

    def test_unknown_outcome_requires_scoped_acknowledgement_and_keeps_usage(self):
        async def uncertain(**kw):
            lease = work_lease.get()
            assert lease is not None
            with Session(self.engine) as session:
                session.add(ProviderCallRecord(id="ambiguous", provider="azure", model="general", owner_id=lease.owner_id,
                    task="translation_aligned", created_at=utc_now().timestamp()-61, status="unknown", tokens=0,
                    characters=100, background_job_id=lease.job_id, background_work_key=lease.identity))
                session.commit()
            raise httpx.ReadTimeout("Private source must never enter status")
        self.llm.translate_text_async.side_effect = uncertain
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        self.worker.process_one_job()
        job = self.jobs(ident, "translate_original")[0]
        self.assertEqual(job.status, "unknown_outcome")
        self.assertNotIn("Private", job.error_message or "")
        self.assertEqual(self.control(ident, action="retry", job_id=job.id).status_code, 400)
        other = self.upload("Der Vogel singt.")
        self.assertEqual(self.control(other, action="retry", job_id=job.id, acknowledge_possible_duplicate_billing=True).status_code, 400)
        self.assertEqual(self.control(ident, action="retry", job_id=job.id, acknowledge_possible_duplicate_billing=True).status_code, 200)
        with Session(self.engine) as session:
            call = session.get(ProviderCallRecord, "ambiguous")
            assert call is not None
            self.assertEqual((call.status, call.characters), ("replay_authorized", 100))
        self.llm.translate_text_async.side_effect = None
        self.drain()
        self.assertEqual(self.jobs(ident, "translate_original")[0].status, "completed")

    def test_configuration_and_budget_blocks_do_not_consume_transient_attempts(self):
        for code, state in [("provider_unavailable", "blocked_configuration"), ("azure_character_limit", "waiting_for_budget")]:
            with self.subTest(code=code):
                ident = self.upload("Der Hund läuft.")
                self.worker.process_one_job()
                self.llm.translate_text_async.side_effect = ProviderBudgetExceeded("Private policy detail", code=code)
                self.worker.process_one_job()
                job = self.jobs(ident, "translate_original")[0]
                self.assertEqual((job.status, job.attempt_count), (state, 0))
                self.assertNotIn("Private", job.error_message or "")
                self.llm.translate_text_async.side_effect = None
                self.drain()

    def test_pause_and_resume_preserve_results_and_do_not_replay_blocked_work(self):
        ident = self.upload()
        self.worker.process_one_job()
        self.worker.process_one_job()
        completed = self.jobs(ident, "translate_original")[0]
        calls = self.llm.translate_text_async.await_count
        self.assertEqual(self.control(ident, action="pause").status_code, 200)
        self.assertFalse(self.worker.process_one_job())
        self.assertTrue(self.data(ident)["workflow_paused"])
        self.assertEqual(self.control(ident, action="resume").status_code, 200)
        self.drain()
        assert completed.id is not None
        saved = self.job_repo.load_job(completed.id)
        assert saved is not None
        self.assertEqual(saved.status, "completed")
        self.assertEqual(self.llm.translate_text_async.await_count, calls + 6)

    def test_stale_lease_cannot_write_even_after_an_earlier_ownership_check(self):
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        job = self.job_repo.claim_next_job("old-worker")
        assert job is not None and job.id is not None
        self.assertTrue(self.job_repo.owns_lease(job.id, "old-worker"))
        row = self.repo.load_sentences(ident, "owner_local_default")[0]
        row.translation = "Stale overwrite"
        with Session(self.engine) as session:
            current = session.get(BackgroundJobRecord, job.id)
            assert current is not None
            current.leased_until = utc_now() - timedelta(seconds=1)
            session.add(current)
            session.commit()
        token = work_lease.set(WorkLease(job.id, "old-worker", job.owner_id, ident))
        try:
            with self.assertRaises(LeaseLostError):
                self.repo.update_sentence(row)
            with self.assertRaises(LeaseLostError):
                self.repo.save_exercise_checkpoint(ident, job.owner_id, "German", {"drafts": []})
        finally:
            work_lease.reset(token)
        self.assertNotEqual(self.repo.load_sentences(ident, job.owner_id)[0].translation, "Stale overwrite")
        self.drain(Worker(self.job_repo, self.service, worker_id="replacement"))
        self.assertEqual(self.jobs(ident, "translate_original")[0].status, "completed")

    def test_expiry_between_mutation_and_commit_rolls_back(self):
        ident = self.upload("Der Hund läuft.")
        job = self.job_repo.claim_next_job("worker", lease_duration_seconds=60)
        assert job is not None and job.id is not None
        token = work_lease.set(WorkLease(job.id, "worker", job.owner_id, ident))
        future = utc_now() + timedelta(seconds=120)
        try:
            with self.assertRaises(LeaseLostError):
                with write_session(self.engine) as session:
                    parent = session.get(TextRecord, ident)
                    assert parent is not None
                    parent.title = "Stale title"
                    session.add(parent)
                    with mock.patch("core.work_context.utc_now", return_value=future):
                        session.commit()
        finally:
            work_lease.reset(token)
        self.assertEqual(self.data(ident)["title"], "Fixture")

    def test_deleted_text_rejects_late_result_and_never_recreates_rows(self):
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        job = self.job_repo.claim_next_job("old-worker")
        assert job is not None and job.id is not None
        row = self.repo.load_sentences(ident, job.owner_id)[0]
        self.client.delete(f"/texts/{ident}")
        token = work_lease.set(WorkLease(job.id, "old-worker", job.owner_id, ident))
        try:
            with self.assertRaises(LeaseLostError):
                self.repo.update_sentence(row)
        finally:
            work_lease.reset(token)
        self.assertEqual(self.client.get(f"/texts/{ident}").status_code, 404)

    def test_cache_replay_does_not_require_configuration_or_provider_calls(self):
        self.service._cache_repository = CacheRepository(self.engine)
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        self.worker.process_one_job()
        row = self.repo.load_sentences(ident, "owner_local_default")[0]
        row.translation, row.status = "", "pending"
        self.repo.update_sentence(row)
        job = self.jobs(ident, "translate_original")[0]
        with Session(self.engine) as session:
            current = session.get(BackgroundJobRecord, job.id)
            assert current is not None
            current.status = "needs_review"
            session.add(current)
            session.commit()
        self.llm.is_configured = False
        self.llm.translate_text_async.reset_mock()
        self.control(ident, action="retry", job_id=job.id)
        self.worker.process_one_job()
        self.llm.translate_text_async.assert_not_awaited()
        self.assertEqual(self.repo.load_sentences(ident, "owner_local_default")[0].status, "processed")

    def test_late_exercise_failure_keeps_old_exercises_and_resumes_same_drafts(self):
        ident = self.upload("Der Hund läuft.")
        parent = self.repo.load_one_text(ident, "owner_local_default")
        assert parent is not None
        parent.intake_options = {**(parent.intake_options or {}), "regenerate_practice": True}
        self.repo.update_text(parent)
        self.repo.save_practice_sentences([PracticeSentenceRecord(owner_id=parent.owner_id, text_id=ident,
            sentence_index=0, sentence="Old usable drill.", translation="Old saved translation.")])
        async def translate(**kw):
            if kw["target_sentence"] == "Das ist Übung Nummer 4.":
                raise RuntimeError("late exercise failure")
            return SentenceTranslation(translation="Saved result.", translation_hints=[])
        self.llm.translate_text_async.side_effect = translate
        self.drain()
        self.assertEqual(self.data(ident)["practice_sentences"][0]["sentence"], "Old usable drill.")
        blocked = next(j for j in self.jobs(ident, "translate_exercise") if j.status == "retry_at")
        self.assertEqual(sum(bool(j.payload.get("result")) for j in self.jobs(ident, "translate_exercise")), 4)
        self.assertEqual(self.llm.draft_practice_sentences_async.await_count, 1)
        calls = self.llm.translate_text_async.await_count
        self.llm.translate_text_async.side_effect = None
        self.control(ident, action="retry", job_id=blocked.id)
        self.drain(Worker(self.job_repo, self.service, worker_id="exercise-restart"))
        self.assertEqual(self.llm.translate_text_async.await_count, calls + 1)
        self.assertEqual(self.llm.draft_practice_sentences_async.await_count, 1)
        self.assertEqual(len(self.data(ident)["practice_sentences"]), 5)

    def test_publication_replay_preserves_later_manual_edits(self):
        ident = self.upload("Der Hund läuft.")
        self.drain()
        publication = self.jobs(ident, "publish_exercises")[0]
        with Session(self.engine) as session:
            row = session.get(PracticeSentenceRecord, self.repo.load_practice_sentences(ident, "owner_local_default")[0].id)
            assert row is not None
            row.translation = "My later correction."
            session.add(row)
            session.commit()
        self.work.publish(publication)  # Recover a crash after publish and before job completion.
        self.assertEqual(self.repo.load_practice_sentences(ident, "owner_local_default")[0].translation, "My later correction.")

    def test_pause_while_request_fails_does_not_auto_restart_it(self):
        entered, release = threading.Event(), threading.Event()
        async def blocked(**_):
            entered.set()
            release.wait(5)
            raise QuotaUnavailable(1)
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        self.llm.translate_text_async.side_effect = blocked
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.worker.process_one_job)
            self.assertTrue(entered.wait(3))
            try:
                self.assertEqual(self.control(ident, action="pause").status_code, 200)
            finally:
                release.set()
            future.result(timeout=5)
        job = self.jobs(ident, "translate_original")[0]
        self.assertEqual(job.status, "paused")
        self.assertFalse(self.worker.process_one_job())
        self.llm.translate_text_async.side_effect = None
        self.control(ident, action="resume")
        with Session(self.engine) as session:
            current = session.get(BackgroundJobRecord, job.id)
            assert current is not None
            current.retry_at = utc_now() - timedelta(seconds=1)
            session.add(current)
            session.commit()
        self.drain()
        self.assertEqual(self.jobs(ident, "translate_original")[0].status, "completed")

    def test_expired_active_job_remains_paused_after_reclaim(self):
        ident = self.upload()
        job = self.job_repo.claim_next_job("departed")
        assert job is not None
        self.control(ident, action="pause")
        with Session(self.engine) as session:
            row = session.get(BackgroundJobRecord, job.id)
            assert row is not None
            row.leased_until = utc_now() - timedelta(seconds=1)
            session.add(row)
            session.commit()
        self.job_repo.reclaim_expired_leases()
        self.assertFalse(self.worker.process_one_job())
        self.assertEqual(self.jobs(ident)[0].status, "paused")

    def test_transient_failures_exhaust_only_the_affected_work_item(self):
        ident = self.upload("Der Hund läuft.")
        self.worker.process_one_job()
        self.llm.translate_text_async.side_effect = RuntimeError("Provider outage")
        for attempt in range(1, 4):
            self.worker.process_one_job()
            job = self.jobs(ident, "translate_original")[0]
            self.assertEqual(job.attempt_count, attempt)
            with Session(self.engine) as session:
                row = session.get(BackgroundJobRecord, job.id)
                assert row is not None
                row.retry_at = utc_now() - timedelta(seconds=1)
                session.add(row)
                session.commit()
        self.assertEqual(self.jobs(ident, "translate_original")[0].status, "dead_letter")
        self.assertEqual(self.llm.translate_text_async.await_count, 3)
        self.assertEqual(self.data(ident)["readiness"]["source"], "ready")

    def test_legacy_checkpoint_adoption_preserves_source_progress_and_saved_translations(self):
        self.service.durable_workflow = False
        ident = self.upload("Der Hund läuft.")
        owner = "owner_local_default"
        sentence = SentenceRecord(text_id=ident, owner_id=owner, paragraph_index=0, sentence_index=0,
            original_text="Der Hund läuft.", translation="Already saved.", status="processed")
        self.repo.save_preparation(ident, owner, "German", [WordFrequencyRecord(text_id=ident, owner_id=owner, word="Hund", count=1)], sentences=[sentence])
        self.client.post(f"/texts/{ident}/progress", json={"sentence_index": 0})
        drafts = [{"sentence": f"Das ist Übung Nummer {i}."} for i in range(5)]
        self.repo.save_exercise_checkpoint(ident, owner, "German", {"drafts": {"sentences": drafts},
            "sentences": [{"sentence": drafts[0]["sentence"], "translation": "Saved exercise.", "translation_hints": []}], "spec": "fixture:model"})
        self.service.durable_workflow = True
        self.assertEqual(self.client.post(f"/texts/{ident}/retry").status_code, 200)
        self.drain()
        data = self.data(ident)
        self.assertEqual(data["completed_sentence_indices"], [0])
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["translation"], "Already saved.")
        self.assertEqual(data["practice_sentences"][0]["translation"], "Saved exercise.")
        self.llm.draft_practice_sentences_async.assert_not_awaited()
        self.assertEqual(self.llm.translate_text_async.await_count, 4)

    def test_long_frozen_source_recovers_only_the_failed_sentence_after_restart(self):
        source = "\n\n".join(" ".join(["Der Hund läuft.", "Die Katze schläft.", "Hallo Welt 😀.", "Er sagt: ‘Guten Tag.’"]) for _ in range(8))
        ident = self.upload(source)
        self.worker.process_one_job()
        rows = self.repo.load_sentences(ident, "owner_local_default")
        target = rows[-1].id
        calls = Counter()
        async def translate(**kw):
            lease = work_lease.get()
            assert lease is not None
            current = self.job_repo.load_job(lease.job_id)
            assert current is not None
            if current.task_type == "translate_original":
                calls[current.payload["sentence_id"]] += 1
                if current.payload["sentence_id"] == target and calls[target] == 1:
                    raise QuotaUnavailable(120)
            return SentenceTranslation(translation="A saved fixture translation.", translation_hints=[])
        self.llm.translate_text_async.side_effect = translate
        self.drain()
        self.assertEqual(self.data(ident)["source_text"], source)
        blocked = next(j for j in self.jobs(ident, "translate_original") if j.payload["sentence_id"] == target)
        self.control(ident, action="retry", job_id=blocked.id)
        self.drain(Worker(self.job_repo, self.service, worker_id="long-restart"))
        self.assertEqual(calls[target], 2)
        self.assertTrue(all(n == 1 for key, n in calls.items() if key != target))
        self.assertEqual([r.id for r in self.repo.load_sentences(ident, "owner_local_default")], [r.id for r in rows])
        self.assertEqual(self.data(ident)["readiness"]["translations"], "ready")

    def test_provider_receipts_cannot_alias_a_new_work_identity(self):
        ident = self.upload()
        job = self.job_repo.claim_next_job("new-worker")
        assert job is not None and job.id is not None
        with Session(self.engine) as session:
            session.add(ProviderCallRecord(id="old-receipt", provider="azure", model="general", owner_id=job.owner_id,
                task="translation_aligned", created_at=utc_now().timestamp()-120, status="unknown", tokens=0, characters=1,
                background_job_id=job.id, background_work_key="different-old-work"))
            session.commit()
        lease = work_lease.set(WorkLease(job.id, "new-worker", job.owner_id, ident, job.work_identity))
        deferred = defer_capacity.set(True)
        try:
            governor = ProviderGovernor(self.engine, fixtures.Settings(azure_monthly_character_limit=100000))
            call = governor.reserve_characters(job.owner_id, 10, "new-request")
            governor.cancel_undispatched_characters(call)
        finally:
            defer_capacity.reset(deferred)
            work_lease.reset(lease)

    def test_old_success_without_a_checkpoint_requires_replay_review(self):
        ident = self.upload()
        job = self.job_repo.claim_next_job("replacement")
        assert job is not None and job.id is not None
        with Session(self.engine) as session:
            session.add(ProviderCallRecord(id="earlier-success", provider="azure", model="general", owner_id=job.owner_id,
                task="translation_aligned", created_at=utc_now().timestamp()-120, status="succeeded", tokens=0, characters=10,
                background_job_id=job.id, background_work_key=job.work_identity))
            session.commit()
        lease = work_lease.set(WorkLease(job.id, "replacement", job.owner_id, ident, job.work_identity))
        deferred = defer_capacity.set(True)
        try:
            governor = ProviderGovernor(self.engine, fixtures.Settings(azure_monthly_character_limit=100000))
            with self.assertRaises(ProviderBudgetExceeded):
                governor.reserve_characters(job.owner_id, 10, "not-dispatched")
        finally:
            defer_capacity.reset(deferred)
            work_lease.reset(lease)

    def test_current_practice_sentence_is_prioritized_without_duplicate_work(self):
        ident = self.upload("Der Hund läuft. Die Katze schläft. Der Vogel singt.")
        self.worker.process_one_job()
        jobs = self.jobs(ident, "translate_original")
        target = jobs[-1]
        self.assertEqual(self.control(ident, action="prioritize", job_id=target.id).status_code, 200)
        self.work.schedule(ident, "owner_local_default")
        self.assertEqual(sum(j.task_type in {"translate_original", "practice_translation"} for j in self.jobs(ident)), 3)
        self.worker.process_one_job()
        assert target.id is not None
        completed = self.job_repo.load_job(target.id)
        assert completed is not None
        self.assertEqual(completed.status, "completed")
        self.assertEqual(self.llm.translate_text_async.call_args.kwargs["target_sentence"], "Der Vogel singt.")

    def test_missing_dictionary_entry_completes_without_retrying_or_retranslating(self):
        self.dictionary.translate_word.side_effect = lambda word, *_: None if word == "Emde" else "Saved definition"
        ident = self.upload("Emde arbeitet hier.")
        self.drain()
        data = self.data(ident)
        dictionary_job = self.jobs(ident, "dictionary_lookup")[0]
        self.assertEqual(dictionary_job.status, "completed")
        self.assertEqual(dictionary_job.attempt_count, 1)
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["readiness"]["dictionary"]["status"], "partial")
        self.assertIn("Emde", data["readiness"]["dictionary"]["error"])
        calls = self.llm.translate_text_async.await_count
        lookups = self.dictionary.translate_word.call_count
        self.assertFalse(self.worker.process_one_job())
        self.assertEqual(self.llm.translate_text_async.await_count, calls)
        self.assertEqual(self.dictionary.translate_word.call_count, lookups)

    def test_dictionary_outage_keeps_a_clear_retryable_error(self):
        from services.dictionary_service import DictionaryLookupUnavailable
        self.dictionary.translate_word.side_effect = DictionaryLookupUnavailable("Synthetic service outage")
        ident = self.upload("Der Hund läuft.")
        self.drain()
        job = self.jobs(ident, "dictionary_lookup")[0]
        self.assertEqual((job.status, job.attempt_count), ("retry_at", 1))
        self.assertIn("dictionary service", job.error_message or "")
        self.assertEqual(self.data(ident)["readiness"]["translations"], "ready")

    def test_bad_raw_alignment_never_becomes_a_teaching_hint_and_no_retranslation(self):
        from schemas.texts import SentenceTranslation, AlignmentMetadata
        import json
        from pathlib import Path
        from schemas.optional_hints import LinkedGroupHints
        from services.hint_validation import bind_group_hints
        case = json.loads((Path(__file__).parents[1] / "fixtures/teaching-hints.json").read_text())[3]
        azure = mock.Mock()
        azure.translate_text_async = mock.AsyncMock(return_value=SentenceTranslation(
            translation=case["translation"], translation_hints=[],
            alignment_metadata=AlignmentMetadata.model_validate({**case["raw_alignment"], "mode":"unavailable", "review_reason":"semantic_hints_pending"})))
        self.service._translation_engine = azure
        self.llm.generate_hints_async = mock.AsyncMock(side_effect=lambda source,*_: bind_group_hints(source, LinkedGroupHints.model_validate(case["draft"])))
        ident = self.upload(case["source"])
        self.worker.process_one_job()
        self.worker.process_one_job()
        before = self.data(ident)
        original = before["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(original["translation_hints"], [])
        self.client.post(f"/texts/{ident}/hints", json={"target_type":"original", "sentence_index":0})
        self.worker.process_one_job()
        after = self.data(ident)["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(after["translation"], original["translation"])
        self.assertEqual(after["alignment_metadata"]["raw_projection"], case["raw_alignment"]["raw_projection"])
        self.assertEqual(after["alignment_metadata"]["derivation_version"], "semantic-hints-v1")
        self.assertEqual(next(h["hint"] for h in after["translation_hints"] if h["words"] == ["dass"]), "that")
        azure.translate_text_async.assert_awaited_once()
        self.llm.translate_text_async.assert_not_awaited()
