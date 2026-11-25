"""Intake retry identity, explicit language rebuilding and durable exercise recovery."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest import mock

import test_text_api as fixtures
from pydantic_ai.usage import RunUsage
from sqlalchemy import Engine
from models.texts import TextRecord
from repositories.text_repository import TextRepository
from schemas.optional_hints import PlainTranslation
from schemas.quality import PracticeDrafts
from schemas.texts import HintGroup, PracticeSentencesResponse, SentenceTranslation
from services.llm_service import LlmService


class IntakeRecoveryTests(unittest.TestCase):
    engine: Engine
    client: fixtures.testclient.TestClient
    llm: mock.Mock
    worker: fixtures.Worker
    job_repo: fixtures.job_repository.JobRepository
    setUp = fixtures.TextApiTests.setUp

    def upload(self, **extra):
        response = self.client.post("/texts", json={"text": "Der Hund läuft.", "language": "German", **extra})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def test_submission_retry_is_atomic_scoped_and_rejects_changed_payload(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda _: self.upload(submission_id="retry-identity"), range(2)))
        self.assertEqual(ids[0], ids[1])
        jobs = self.job_repo.load_jobs_by_text(ids[0], "owner_local_default")
        self.assertEqual(len(jobs), 1)
        changed = self.client.post("/texts", json={"text": "Different source.", "language": "German", "submission_id": "retry-identity"})
        self.assertEqual(changed.status_code, 400)
        repo = TextRepository(self.engine)
        other, _ = repo.save_text_with_job(TextRecord(owner_id="other", title="Other", submission_id="retry-identity", submission_hash="other"), "process_text", {}, [], [])
        self.assertNotEqual(other.id, ids[0])
        self.assertNotEqual(self.upload(submission_id="intentional-copy"), ids[0])

    def test_language_rebuild_requires_confirmation_and_reprocesses(self):
        self.llm.generate_practice_sentences_async.return_value = PracticeSentencesResponse(sentences=[])
        ident = self.upload()
        self.worker.process_one_job()
        path = f"/texts/{ident}"
        self.client.post(path + "/progress", json={"sentence_index": 0})
        before = self.client.get(path).json()["data"]
        response = self.client.patch(path, json={"language": "French"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(path).json()["data"], before)
        response = self.client.patch(path, json={"language": "French", "reprocess_language": True})
        self.assertEqual(response.status_code, 200, response.text)
        rebuilt = response.json()["data"]
        self.assertEqual(rebuilt["source_text"], before["source_text"])
        self.assertEqual(rebuilt["original_paragraphs"], [])
        self.assertEqual(rebuilt["completed_sentences"], 0)
        self.llm.translate_text_async.reset_mock()
        self.worker.process_one_job()
        self.assertEqual(self.llm.translate_text_async.call_args.kwargs["source_language"], "French")

    def test_language_rebuild_rejects_an_active_worker(self):
        ident = self.upload()
        self.worker.process_one_job()
        self.client.post(f"/texts/{ident}/retry", json={})
        claimed = self.job_repo.claim_next_job("synthetic-worker")
        self.assertIsNotNone(claimed)
        response = self.client.patch(f"/texts/{ident}", json={"language": "French", "reprocess_language": True})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Wait", response.json()["detail"])

    def test_language_change_rejects_an_active_worker_before_preparation(self):
        ident = self.upload()
        self.assertIsNotNone(self.job_repo.claim_next_job("synthetic-worker"))
        path = f"/texts/{ident}"
        response = self.client.patch(path, json={"language": "French"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Wait", response.json()["detail"])
        self.assertEqual(self.client.get(path).json()["data"]["language"], "German")

    def test_saved_drafts_resume_after_late_translation_failure(self):
        repo = TextRepository(self.engine)
        parent = repo.save_text(TextRecord(title="Checkpoint", language="German"))
        assert parent.id is not None
        ident = parent.id
        drafts = PracticeDrafts.model_validate({"sentences": [{"sentence": f"Übung {n}."} for n in range(5)]})
        first = object.__new__(LlmService)
        first.translation_engine = None
        generate = mock.AsyncMock(side_effect=[(drafts, RunUsage(), "fixture:model"),
            (PlainTranslation(translation="First saved result."), RunUsage(), "fixture:model"), RuntimeError("late failure")])
        def save(state):
            repo.save_exercise_checkpoint(ident, parent.owner_id, parent.language, state)
        with mock.patch.object(first, "_generate_once", generate):
            with self.assertRaisesRegex(RuntimeError, "late failure"):
                asyncio.run(first._generate_practice(["Hund"], parent.owner_id, "German", None, checkpoint=save))
        saved = repo.load_one_text(ident, parent.owner_id)
        assert saved is not None and saved.intake_options is not None
        checkpoint = saved.intake_options["exercise_checkpoint"]
        self.assertEqual(len(checkpoint["sentences"]), 1)
        self.assertEqual(len(checkpoint["drafts"]["sentences"]), 5)
        # A fresh service resumes the same persisted drafts, without a generation call.
        second = object.__new__(LlmService)
        second.translation_engine = None
        translate = mock.AsyncMock(return_value=(PlainTranslation(translation="Resumed result."), RunUsage(), "fixture:model"))
        with mock.patch.object(second, "_generate_once", translate):
            result, _, _ = asyncio.run(second._generate_practice(["Hund"], parent.owner_id, "German", None, resume=checkpoint, checkpoint=save))
        self.assertEqual(translate.call_count, 4)
        self.assertTrue(all(call.args[0] == "translation_plain" for call in translate.call_args_list))
        self.assertEqual(result.sentences[0].translation, "First saved result.")
        self.assertEqual([s.sentence for s in result.sentences], [s.sentence for s in drafts.sentences])

    def test_incomplete_hints_rebuild_and_manual_edits_are_protected(self):
        self.llm.translate_text_async.return_value = SentenceTranslation(translation="The dog runs.",
            translation_hints=[HintGroup(words=["Der", "Hund", "läuft"], hint="", available=False)])
        self.llm.generate_practice_sentences_async.return_value = PracticeSentencesResponse(sentences=[])
        ident = self.upload()
        self.worker.process_one_job()
        repo = TextRepository(self.engine)
        row = repo.load_sentences(ident, "owner_local_default")[0]
        row.alignment_metadata = {"mode": "unavailable", "review_reason": "alignment_derivation_failed"}
        repo.update_sentence(row)
        repo.queue_hints(ident, row.owner_id, target_type="original", sentence_index=0, retry=True)
        jobs = self.job_repo.load_jobs_by_text(ident, row.owner_id)
        payload = next(j.payload for j in reversed(jobs) if j.task_type == "practice_hints")
        self.assertIsNotNone(repo.hint_snapshot(ident, row.owner_id, payload))
        hints = [HintGroup(words=["Der", "Hund", "läuft"], hint="The dog runs")]
        self.assertTrue(repo.save_hints(ident, row.owner_id, payload, row.original_text, row.translation or "", hints, {"mode": "aligned"}))
        self.assertEqual(repo.load_sentences(ident, row.owner_id)[0].alignment_metadata, {"mode": "aligned"})
        # Reusing an old rebuild snapshot must not overwrite newer annotations.
        self.assertFalse(repo.save_hints(ident, row.owner_id, payload, row.original_text, row.translation or "", hints))
        row.alignment_metadata = {"mode": "unavailable", "review_reason": "manual_edit"}
        repo.update_sentence(row)
        self.assertIsNone(repo.hint_snapshot(ident, row.owner_id, payload))
        count = len(self.job_repo.load_jobs_by_text(ident, row.owner_id))
        repo.queue_hints(ident, row.owner_id, target_type="original", sentence_index=0, retry=True)
        self.assertEqual(len(self.job_repo.load_jobs_by_text(ident, row.owner_id)), count)
