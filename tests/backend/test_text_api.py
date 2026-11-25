"""Test real HTTP routes, NLP, background processing, and SQLite persistence.

Only the external LLM and dictionary responses are replaced with fixtures.
"""

from __future__ import annotations

import os
from datetime import timedelta
import pathlib
import sys
import tempfile
import asyncio
import threading
import time
import unittest
from unittest import mock

from fastapi import testclient
from pydantic_ai import models as ai_models
import sqlmodel

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

# Application wiring must never use local credentials or the user's database.
with mock.patch.dict(os.environ, {
    "DEEPSEEK_API_KEY": "test-only-not-a-real-key",
    "DATABASE_URL": "sqlite://",
}):
    import app
    import app_state
    from api.routes import texts, vocabulary
    from core.settings import Settings
    from worker import Worker
    from models.jobs import BackgroundJobRecord, utc_now
    from core import database
    from repositories import job_repository, text_repository
    from schemas import texts as schemas
    from services import dictionary_service
    from services import llm_service
    from services import preprocessing_service
    from services import text_service
    from services.vocabulary_service import VocabularyService


class TextApiTests(unittest.TestCase):
    """Run the public text lifecycle against an isolated on-disk database."""

    def setUp(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        test_url = getattr(self, "database_url_override", f"sqlite:///{directory}/test.sqlite")
        self.engine = sqlmodel.create_engine(test_url,
            connect_args={"check_same_thread": False} if test_url.startswith("sqlite") else {})
        sqlmodel.SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        llm = mock.Mock(spec=llm_service.LlmService)
        self.llm = llm
        llm.is_configured = True
        llm.extract_metadata.return_value = schemas.GeneratedMetadata(
            title="Test garden", difficulty_level="A1", language="German"
        )
        llm.translate_sentence_async = mock.AsyncMock(
            return_value=schemas.SentenceTranslation(
                translation="A test translation.",
                translation_hints=[schemas.HintGroup(
                    words=["Hund"], hint="dog"
                )],
            )
        )
        llm.translate_text_async = llm.translate_sentence_async
        llm.generate_practice_sentences_async = mock.AsyncMock(
            return_value=schemas.PracticeSentencesResponse.model_validate({
                "sentences": [{
                    "sentence": "Der Hund spielt.",
                    "translation": "The dog plays.",
                    "translation_hints": [],
                }],
            })
        )
        dictionary = mock.Mock(spec=dictionary_service.DictionaryService)
        dictionary.translate_word.return_value = "A test definition."
        self.dictionary = dictionary
        self.preprocessing = preprocessing_service.PreprocessingService()
        self.job_repo = job_repository.JobRepository(self.engine)
        service = text_service.TextService(
            text_repository.TextRepository(self.engine),
            llm,
            self.preprocessing,
            dictionary,
            job_repository=self.job_repo,
            durable_workflow=False,
        )
        self.worker = Worker(self.job_repo, service, poll_interval=.02)
        self.enterContext(mock.patch.object(vocabulary, "vocabulary_service", VocabularyService(
            text_repository.TextRepository(self.engine), dictionary,
        )))
        self.enterContext(mock.patch.object(app_state, "job_repository", self.job_repo))
        self.enterContext(mock.patch.object(database, "engine", self.engine))
        self.enterContext(mock.patch.object(app_state, "text_service", service))
        self.enterContext(mock.patch.object(texts, "text_service", service))
        self.enterContext(mock.patch.object(
            ai_models, "ALLOW_MODEL_REQUESTS", False
        ))
        self.client = self.enterContext(testclient.TestClient(app.create_app(Settings(embedded_worker_enabled=False))))

    def enable_batch_fixture(self):
        from services.translation_batches import plan_batches
        self.llm.supports_sentence_batches = True
        self.llm.plan_translation_batches.side_effect = lambda items, title, context, paragraphs, language: plan_batches(
            items, title, context, paragraphs, language, max_input_tokens=6000,
            max_request_bytes=32000, max_output_tokens=8192)

    def test_paragraph_batch_saves_valid_siblings_and_retry_only_targets_unfinished_sentence(self):
        from services.translation_batches import BatchResult
        from services.hint_validation import source_tokens
        self.enable_batch_fixture()
        def batch(**kwargs):
            items = kwargs["items"]
            return BatchResult(translations={s.sentence_id: schemas.SentenceTranslation(
                translation=f"Saved {s.sentence_id}", translation_hints=[schemas.HintGroup(words=[word], hint="meaning") for word in source_tokens(s.text)])
                for s in items if s.sentence_id != 1}, failed_ids={1})
        self.llm.translate_batch_async.side_effect = batch
        self.llm.translate_sentence_async.side_effect = RuntimeError("Synthetic failed sentence")
        response = self.client.post("/texts", json={"text": "Der Hund läuft. Die Katze schläft. Das Kind lacht.", "language": "German"})
        ident = response.json()["id"]
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        sentences = data["original_paragraphs"][0]["sentences"]
        self.assertEqual([s["translation"] for s in sentences], ["Saved 0", "", "Saved 2"])
        self.assertEqual(self.llm.translate_batch_async.await_count, 1)
        self.assertEqual(self.llm.translate_sentence_async.await_count, 1)
        self.assertEqual(self.llm.translate_sentence_async.call_args.kwargs["target_sentence"], "Die Katze schläft.")
        self.client.post(f"/texts/{ident}/progress", json={"sentence_index": 0})
        self.llm.translate_sentence_async.side_effect = None
        self.llm.translate_sentence_async.return_value = schemas.SentenceTranslation(translation="Recovered", translation_hints=[])
        self.client.post(f"/texts/{ident}/retry")
        self.worker.process_one_job()
        after = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual([s["translation"] for s in after["original_paragraphs"][0]["sentences"]], ["Saved 0", "Recovered", "Saved 2"])
        self.assertEqual(self.llm.translate_batch_async.await_count, 1)
        self.assertEqual(after["completed_sentence_indices"], [0])
        self.assertEqual(self.llm.translate_sentence_async.await_count, 2)
        self.assertIn("Der Hund läuft.", self.llm.translate_sentence_async.call_args.kwargs["context"])

    def test_batch_save_rejects_hints_for_a_different_destination_sentence(self):
        from services.translation_batches import BatchResult
        self.enable_batch_fixture()
        self.llm.translate_batch_async.return_value = BatchResult(translations={
            0: schemas.SentenceTranslation(translation="Wrong row", translation_hints=[schemas.HintGroup(words=["Katze"], hint="cat")]),
            1: schemas.SentenceTranslation(translation="Wrong row", translation_hints=[schemas.HintGroup(words=["Hund"], hint="dog")]),
        })
        response = self.client.post("/texts", json={"text": "Der Hund läuft. Die Katze schläft.", "language": "German"})
        ident = response.json()["id"]
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertTrue(all(not sentence["translation"] for p in data["original_paragraphs"] for sentence in p["sentences"]))
        self.assertEqual(data["status"], "failed")

    def test_batch_transport_failure_does_not_fan_out_and_preserves_source(self):
        self.enable_batch_fixture()
        self.llm.translate_batch_async.side_effect = RuntimeError("Synthetic outage")
        response = self.client.post("/texts", json={"text": "Der Hund läuft. Die Katze schläft.", "language": "German"})
        ident = response.json()["id"]
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(data["source_text"], "Der Hund läuft. Die Katze schläft.")
        self.assertEqual(self.llm.translate_batch_async.await_count, 1)
        self.llm.translate_sentence_async.assert_not_called()
        self.assertEqual(data["status"], "failed")

    def test_singleton_translation_pressure_is_bounded_to_three_and_context_is_local(self):
        from services.hint_validation import source_tokens
        active = 0
        peak = 0
        contexts = []
        async def translate(**kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            contexts.append(kwargs["context"])
            try:
                await asyncio.sleep(.01)
                return schemas.SentenceTranslation(translation="Test translation.", translation_hints=[
                    schemas.HintGroup(words=[word], hint="meaning") for word in source_tokens(kwargs["target_sentence"])])
            finally:
                active -= 1
        self.llm.translate_sentence_async.side_effect = translate
        text = "Der Hund läuft. Die Katze schläft. Das Kind lacht. Der Vogel singt. Die Sonne scheint. Der Baum wächst."
        response = self.client.post("/texts", json={"text": text, "language": "German"})
        ident = response.json()["id"]
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(peak, 3)
        self.assertTrue(all(len(context) <= 1000 for context in contexts))
        self.assertEqual(contexts[0], "After target: Die Katze schläft.")
        self.assertNotIn("Der Baum wächst.", contexts[0])

    def test_import_preview_has_no_saved_text_or_provider_calls(self):
        from schemas.imports import ImportPreview, SourceImport
        draft = ImportPreview(text="Hallo Welt.", source=SourceImport(url="https://example.com/news", kind="article", original_text="Hallo Welt."))
        with mock.patch.object(texts, "preview_url", return_value=draft):
            response = self.client.post("/texts/import-preview", json={"url": "https://example.com/news", "language": "German"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/texts/titles").json()["titles"], [])
        self.llm.extract_metadata.assert_not_called()

    def test_import_retains_extracted_source_and_edited_practice_after_processing(self):
        evidence = {"url": "https://www.youtube.com/watch?v=abcdefghijk", "kind": "youtube", "original_text": "Der Hund läuft.", "title": "News", "author": "SZ", "language": "German", "caption_type": "automatic", "cues": [{"start": 0, "end": 2, "text": "Der Hund läuft."}]}
        response = self.client.post("/texts", json={"text": "Der kleine Hund läuft.", "language": "German", "title": "My excerpt", "author": "SZ", "source_import": evidence})
        self.assertEqual(response.status_code, 200, response.text)
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        self.assertEqual(data["source_import"], evidence)
        self.assertEqual(data["source_text"], "Der kleine Hund läuft.")
        self.assertEqual(data["title"], "My excerpt")

    def test_import_errors_are_actionable_and_do_not_save(self):
        from services.web_import import ImportFailure
        with mock.patch.object(texts, "preview_url", side_effect=ImportFailure("No captions found")):
            response = self.client.post("/texts/import-preview", json={"url": "https://youtu.be/abcdefghijk"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("No captions", response.json()["detail"])
        self.assertEqual(self.client.get("/texts/titles").json()["titles"], [])

    def _upload(self) -> str:
        response = self.client.post("/texts", json={
            "text": "Der kleine Hund läuft im Garten. Die Sonne scheint.",
            "language": "German",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.worker.process_one_job()
        return self.client.get("/texts/titles").json()["titles"][0]["id"]

    def test_upload_persists_source_and_job_without_nlp_or_provider_work(self) -> None:
        source = "Le petit chat dort. Il rêve."
        with mock.patch.object(self.preprocessing, "process_text") as preprocess:
            response = self.client.post("/texts", json={"text": source, "filtering_method": "llm"})
            self.assertEqual(response.status_code, 200)
            preprocess.assert_not_called()
        self.llm.extract_metadata.assert_not_called()
        self.llm.filter_meaningful_words.assert_not_called()
        self.llm.translate_sentence_async.assert_not_called()
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        self.assertEqual(data["source_text"], source)
        self.assertEqual(data["original_paragraphs"], [])
        jobs = self.job_repo.load_jobs_by_text(response.json()["id"], "owner_local_default")
        jobs = [job for job in jobs if job.task_type == "process_text"]
        self.assertEqual([(job.status, job.attempt_count) for job in jobs], [("pending", 0)])
        self.assertNotIn(source, str(jobs[0].payload))

    def test_original_ready_during_metadata_wait_and_user_edits_survive(self) -> None:
        started, release = threading.Event(), threading.Event()
        inferred = schemas.GeneratedMetadata(title="Inferred title", language="French", difficulty_level="B1")
        def metadata(*args, **kwargs):
            started.set()
            release.wait(10)
            return inferred
        self.llm.extract_metadata.side_effect = metadata
        response = self.client.post("/texts", json={"text": "Der Hund läuft. Die Sonne scheint.", "language": "German"})
        path = f"/texts/{response.json()['id']}"
        thread = threading.Thread(target=self.worker.process_one_job)
        thread.start()
        try:
            self.assertTrue(started.wait(10))
            data = self.client.get(path).json()["data"]
            self.assertEqual(data["enrichment_stage"], "analyzing_metadata")
            self.assertEqual(data["total_sentences"], 2)
            sentence_ids = [s.id for s in app_state.text_service._repository.load_sentences(response.json()["id"], "owner_local_default")]
            self.assertEqual(self.client.post(path+"/progress", json={"sentence_index": 0}).status_code, 200)
            self.assertEqual(self.client.patch(path, json={"title": "My chosen title"}).status_code, 200)
        finally:
            release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["title"], "My chosen title")
        self.assertEqual(data["language"], "German")
        self.assertEqual(data["difficulty_level"], "B1")
        self.assertEqual(data["completed_sentence_indices"], [0])
        # Regeneration stays off the request path and never replaces sentence positions.
        with mock.patch.object(self.preprocessing, "process_text", wraps=self.preprocessing.process_text) as prepare:
            self.client.post(path+"/regenerate-words")
            prepare.assert_not_called()
            self.worker.process_one_job()
        self.assertEqual([s.id for s in app_state.text_service._repository.load_sentences(response.json()["id"], "owner_local_default")], sentence_ids)
        self.assertEqual(self.client.get(path).json()["data"]["completed_sentence_indices"], [0])

    def test_legacy_ai_filter_choice_uses_local_extraction_without_filter_call(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"
        before = self.client.get(path).json()["data"]
        self.llm.filter_meaningful_words.side_effect = RuntimeError("Provider unavailable")
        response = self.client.post(path+"/regenerate-words", json={"filtering_method": "llm"})
        self.assertEqual(response.status_code, 200)
        self.llm.filter_meaningful_words.assert_not_called()
        self.worker.process_one_job()
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "processed")
        self.llm.filter_meaningful_words.assert_not_called()
        self.assertEqual(data["top_words"], before["top_words"])
        self.assertEqual(data["practice_sentences"], before["practice_sentences"])

    def test_failed_language_detection_retries_persisted_source(self) -> None:
        self.llm.extract_metadata.side_effect = RuntimeError("Provider unavailable")
        source = "Le petit chat dort."
        response = self.client.post("/texts", json={"text": source})
        path = f"/texts/{response.json()['id']}"
        self.worker.process_one_job()
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "failed")
        self.assertIn("Choose German", data["error_message"])
        self.assertEqual(data["source_text"], source)
        self.llm.extract_metadata.side_effect = None
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(title="French", language="French", difficulty_level="A1")
        self.client.post(path+"/retry")
        self.worker.process_one_job()
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["language"], "French")

    def test_translation_retry_reuses_preparation_checkpoint(self) -> None:
        self.llm.translate_sentence_async.side_effect = RuntimeError("Provider unavailable")
        text_id = self._upload()
        path = f"/texts/{text_id}"
        before = self.client.get(path).json()["data"]
        self.llm.translate_sentence_async.side_effect = None
        self.client.post(path+"/retry")
        with mock.patch.object(self.preprocessing, "process_text", side_effect=AssertionError("Must not repeat NLP")) as prepare:
            self.assertTrue(self.worker.process_one_job())
            prepare.assert_not_called()
        after = self.client.get(path).json()["data"]
        self.assertEqual(after["status"], "processed")
        self.assertEqual([s["text"] for p in before["original_paragraphs"] for s in p["sentences"]],
                         [s["text"] for p in after["original_paragraphs"] for s in p["sentences"]])

    def test_http_intake_two_workers_and_active_retry_share_one_job(self) -> None:
        started, release = threading.Event(), threading.Event()

        async def translate(**kwargs):
            started.set()
            await asyncio.to_thread(release.wait, 10)
            return schemas.SentenceTranslation(translation="Saved translation", translation_hints=[])

        self.llm.translate_sentence_async.side_effect = translate
        response = self.client.post("/texts", json={"text": "Der Hund läuft.", "language": "German"})
        self.assertEqual(response.status_code, 200)
        text_id = response.json()["id"]
        self.llm.translate_sentence_async.assert_not_called()
        self.assertEqual(self.client.get(f"/texts/{text_id}").json()["data"]["status"], "processing")
        # Repeated pending retries reuse one durable record.
        self.assertEqual(self.client.post(f"/texts/{text_id}/retry").status_code, 200)
        thread = threading.Thread(target=self.worker.process_one_job)
        thread.start()
        try:
            self.assertTrue(started.wait(10))
            competitor = Worker(self.job_repo, app_state.text_service, worker_id="competitor")
            self.assertFalse(competitor.process_one_job())
            self.assertEqual(self.client.post(f"/texts/{text_id}/retry").status_code, 400)
            self.assertEqual(self.client.post(f"/texts/{text_id}/regenerate-words").status_code, 400)
        finally:
            release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.client.get(f"/texts/{text_id}").json()["data"]["status"], "processed")
        jobs = self.job_repo.load_jobs_by_text(text_id, "owner_local_default")
        jobs = [job for job in jobs if job.task_type == "process_text"]
        self.assertEqual([(j.status, j.attempt_count) for j in jobs], [("completed", 1)])
        self.assertEqual(self.llm.translate_sentence_async.call_count, 1)
        self.assertEqual(self.llm.generate_practice_sentences_async.call_count, 1)

    def test_expired_inflight_worker_does_not_overwrite_replacement(self) -> None:
        started, release = threading.Event(), threading.Event()
        async def translate(**kwargs):
            if self.llm.translate_sentence_async.call_count == 1:
                started.set()
                await asyncio.to_thread(release.wait, 10)
                value = "Stale translation"
            else:
                value = "Replacement translation"
            return schemas.SentenceTranslation(translation=value, translation_hints=[])
        self.llm.translate_sentence_async.side_effect = translate
        response = self.client.post("/texts", json={"text": "Der Hund läuft.", "language": "German"})
        text_id = response.json()["id"]
        thread = threading.Thread(target=self.worker.process_one_job)
        thread.start()
        try:
            self.assertTrue(started.wait(10))
            jobs = self.job_repo.load_jobs_by_text(text_id, "owner_local_default")
            jobs = [job for job in jobs if job.task_type == "process_text"]
            with sqlmodel.Session(self.engine) as session:
                row = session.get(BackgroundJobRecord, jobs[0].id)
                assert row is not None
                row.leased_until = utc_now() - timedelta(seconds=1)
                session.add(row)
                session.commit()
            # Even a replacement with the same configured worker ID has a unique lease token.
            replacement = Worker(self.job_repo, app_state.text_service, worker_id=self.worker.worker_id)
            self.assertTrue(replacement.process_one_job())
        finally:
            release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["translation"], "Replacement translation")
        jobs = self.job_repo.load_jobs_by_text(text_id, "owner_local_default")
        jobs = [job for job in jobs if job.task_type == "process_text"]
        self.assertEqual([(j.status, j.attempt_count) for j in jobs], [("completed", 2)])
        self.assertEqual(self.llm.generate_practice_sentences_async.call_count, 1)

    def test_embedded_worker_resumes_durable_queue_for_all_owners(self) -> None:
        response = self.client.post("/texts", json={"text": "Der Hund läuft.", "language": "German"}, headers={"X-Owner-Id": "other-owner"})
        self.assertEqual(response.status_code, 200)
        text_id = response.json()["id"]
        # Start a fresh API lifespan; recovery comes from the queue, not an owner-specific text scan.
        with testclient.TestClient(app.create_app(Settings(embedded_worker_enabled=True))) as client:
            jobs = self.job_repo.load_jobs_by_text(text_id, "other-owner")
            jobs = [job for job in jobs if job.task_type == "process_text"]
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                jobs = self.job_repo.load_jobs_by_text(text_id, "other-owner")
                jobs = [job for job in jobs if job.task_type == "process_text"]
                if jobs[0].status == "completed":
                    break
                time.sleep(.02)
            self.assertEqual(jobs[0].status, "completed")
            self.assertEqual(client.get(f"/texts/{text_id}").status_code, 404)
        self.assertEqual(self.llm.translate_sentence_async.call_count, 1)

    def test_learned_state_is_reversible_account_language_global_and_preserves_counts(self) -> None:
        repo, first, second, german, foreign = self._seed_account_vocabulary()
        assert first.id and second.id and german.id and foreign.id
        original_rows = [row.model_dump() for row in repo.load_vocabulary_rows(first.owner_id, "French")]
        response = self.client.patch("/vocabulary/learned", json={"language":" French ", "word":"e\u0301cole", "learned":True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["learned"])
        self.client.patch("/vocabulary/learned", json={"language":"French", "word":"école", "learned":True})
        self.assertEqual(repo.load_learned_words(first.owner_id, "French"), {"école"})
        self.assertEqual(self.client.get("/vocabulary?language=French&q=école").json()["total"], 0)
        learned = self.client.get(f"/vocabulary?language=French&text_id={second.id}&status=learned").json()
        self.assertEqual(learned["words"][0]["count"],5)
        self.assertEqual(learned["words"][0]["language_count"],8)
        self.assertTrue(learned["words"][0]["learned"])
        self.assertEqual(self.client.get("/vocabulary?language=German&q=école").json()["total"],1)
        self.assertEqual(self.client.get("/vocabulary?language=French&q=école", headers={"X-Owner-Id":"other-reader"}).json()["total"],1)
        self.assertEqual(original_rows,[row.model_dump() for row in repo.load_vocabulary_rows(first.owner_id,"French")])
        self.assertEqual(self.client.patch("/vocabulary/learned", json={"language":"French", "word":"absent", "learned":True}).status_code,404)
        self.assertEqual(self.client.patch("/vocabulary/learned", json={"language":"French", "word":"mot00", "learned":True}, headers={"X-Owner-Id":"other-reader"}).status_code,404)
        response = self.client.patch("/vocabulary/learned", json={"language":"French", "word":"école", "learned":False})
        self.assertFalse(response.json()["learned"])
        self.assertEqual(self.client.get("/vocabulary?language=French&q=école").json()["words"][0]["count"],8)
        self.assertEqual(self.llm.mock_calls,[])
        self.dictionary.translate_word.assert_not_called()

    def test_learned_words_leave_preview_and_future_exercise_seeds_but_keep_saved_exercises(self) -> None:
        text_id = self._upload()
        before = self.client.get(f"/texts/{text_id}").json()["data"]
        word = "Hund"
        self.assertIn(word,[item["word"] for item in before["top_words"]])
        calls_before = self.llm.generate_practice_sentences_async.call_count
        response = self.client.patch("/vocabulary/learned", json={"language":"German", "word":word, "learned":True})
        self.assertEqual(response.status_code,200)
        after = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertNotIn(word,[item["word"] for item in after["top_words"]])
        for key in before:
            if key != "top_words":
                self.assertEqual(before[key],after[key],key)
        self.assertEqual(self.llm.generate_practice_sentences_async.call_count,calls_before)
        self.client.post(f"/texts/{text_id}/regenerate-words")
        self.worker.process_one_job()
        seeds = self.llm.generate_practice_sentences_async.call_args.args[0]
        self.assertNotIn(word,seeds)
        self.assertNotIn("der",seeds)
        context = self.llm.generate_practice_sentences_async.call_args.kwargs["learning_context"]
        self.assertEqual(context["learned_words"],[word])
        self.assertNotIn([word],[unit["words"] for unit in context["lexical_units"]])
        self.client.patch("/vocabulary/learned", json={"language":"German", "word":word, "learned":False})
        self.assertIn(word,[item["word"] for item in self.client.get(f"/texts/{text_id}").json()["data"]["top_words"]])

    def test_all_content_words_learned_skips_new_exercises_without_erasing_saved_ones(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"
        before = self.client.get(path).json()["data"]
        for item in before["top_words"]:
            self.client.patch("/vocabulary/learned",json={"language":"German","word":item["word"],"learned":True})
        calls = self.llm.generate_practice_sentences_async.call_count
        self.client.post(path+"/regenerate-words")
        self.worker.process_one_job()
        after = self.client.get(path).json()["data"]
        self.assertEqual(after["top_words"],[])
        self.assertEqual(after["practice_sentences"],before["practice_sentences"])
        self.assertEqual(self.llm.generate_practice_sentences_async.call_count,calls)
        self.assertTrue(self.client.get("/vocabulary?language=German&status=all").json()["total"])

    def test_learning_survives_source_deletion_and_applies_to_a_new_source(self) -> None:
        from models.texts import WordFrequencyRecord
        repo, first, second, _, _ = self._seed_account_vocabulary()
        self.client.patch("/vocabulary/learned",json={"language":"French","word":"école","learned":True})
        self.client.delete(f"/texts/{first.id}")
        self.client.delete(f"/texts/{second.id}")
        self.assertIn("école",repo.load_learned_words(first.owner_id,"French"))
        fresh = repo.save_text(text_repository.TextRecord(title="New source",language="French"))
        assert fresh.id
        repo.save_word_frequencies([WordFrequencyRecord(text_id=fresh.id,word="école",count=4)])
        self.assertEqual(self.client.get("/vocabulary?language=French&q=école").json()["total"],0)
        learned = self.client.get("/vocabulary?language=French&q=école&status=learned").json()
        self.assertEqual(learned["words"][0]["count"],4)

    def test_elided_adjectives_and_unclassified_forms_survive_full_api_readback(self) -> None:
        source = "Eine düst’re Wolke mir. Eine foo’bar Wolke."
        response = self.client.post("/texts",json={"text":source,"language":"German","title":"Elision regression"})
        self.assertEqual(response.status_code,200)
        text_id = response.json()["id"]
        self.worker.process_one_job()
        page = self.client.get(f"/vocabulary?language=German&text_id={text_id}&kind=content").json()
        entry = next(word for word in page["words"] if word["word"]=="düster")
        self.assertEqual(entry["word_kinds"],["content"])
        detail = self.client.get("/vocabulary/word?language=German&word=düster").json()
        self.assertEqual(detail["forms"],[{"form":"düst’re","pos":"ADJ","count":1,"analysis_form":"düstere"}])
        unknown = self.client.get(f"/vocabulary?language=German&text_id={text_id}&kind=unclassified").json()
        self.assertEqual([word["word"] for word in unknown["words"]],["foo’bar"])
        self.assertEqual(self.client.get(f"/vocabulary?language=German&text_id={text_id}&kind=other").json()["words"],[])
        before = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual(before["original_paragraphs"][0]["sentences"][0]["text"],"Eine düst’re Wolke mir.")
        self.client.patch("/vocabulary/learned",json={"language":"German","word":"düster","learned":True})
        self.assertNotIn("düster",[word["word"] for word in self.client.get(f"/texts/{text_id}").json()["data"]["top_words"]])
        refreshed = self.client.post(f"/texts/{text_id}/vocabulary/rebuild")
        self.assertEqual(refreshed.status_code,200,refreshed.text)
        after = refreshed.json()["data"]
        for key in before:
            if key != "top_words":
                self.assertEqual(before[key],after[key],key)
        self.assertTrue(self.client.get("/vocabulary/word?language=German&word=düster").json()["learned"])

    def test_word_type_filters_count_occurrences_by_role_and_keep_source_forms(self) -> None:
        from models.texts import WordFrequencyRecord
        repo = text_repository.TextRepository(self.engine)
        record = repo.save_text(text_repository.TextRecord(title="Mixed grammar",language="English"))
        assert record.id
        repo.save_word_frequencies([
            WordFrequencyRecord(text_id=record.id,word="that",count=3, forms=[{"form":"That","pos":"DET","count":1},{"form":"that","pos":"SCONJ","count":2}]),
            WordFrequencyRecord(text_id=record.id,word="have",count=4, forms=[{"form":"has","pos":"AUX","count":3},{"form":"have","pos":"VERB","count":1}]),
            WordFrequencyRecord(text_id=record.id,word="cat",count=2, forms=[{"form":"cats","pos":"NOUN","count":2}]),
        ])
        content = self.client.get("/vocabulary?language=English&kind=content").json()
        function = self.client.get("/vocabulary?language=English&kind=function").json()
        everything = self.client.get("/vocabulary?language=English").json()
        self.assertEqual(sum(w["count"] for w in content["words"]),3)
        self.assertEqual(sum(w["count"] for w in function["words"]),6)
        self.assertEqual(everything["occurrences"],9)
        self.assertEqual(next(w for w in content["words"] if w["word"]=="have")["count"],1)
        detail = self.client.get("/vocabulary/word?language=English&word=have").json()
        self.assertEqual(sum(form["count"] for form in detail["forms"]),4)
        preview = self.client.get(f"/texts/{record.id}").json()["data"]["top_words"]
        self.assertEqual([(w["word"],w["count"]) for w in preview],[("have",4),("cat",2)])

    def test_local_vocabulary_refresh_preserves_other_content_definitions_and_learning(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"
        self.client.post(path+"/progress",json={"sentence_index":0})
        before = self.client.get(path).json()["data"]
        word = before["top_words"][0]["word"]
        self.client.patch("/vocabulary/learned",json={"language":"German","word":word,"learned":True})
        self.llm.reset_mock()
        self.dictionary.translate_word.reset_mock()
        response = self.client.post(path+"/vocabulary/rebuild")
        self.assertEqual(response.status_code,200,response.text)
        after = response.json()["data"]
        for key in before:
            if key != "top_words":
                self.assertEqual(before[key],after[key],key)
        full = self.client.get(f"/vocabulary?language=German&text_id={text_id}&status=all").json()
        self.assertEqual(full["incomplete_texts"],0)
        self.assertTrue(any("function" in item["word_kinds"] for item in full["words"]))
        saved_word = next(item for item in full["words"] if item["word"]==word)
        self.assertTrue(saved_word["learned"])
        self.assertTrue(saved_word["translation"])
        self.assertEqual(self.llm.mock_calls,[])
        self.dictionary.translate_word.assert_not_called()
        self.assertEqual(self.client.post(path+"/vocabulary/rebuild",headers={"X-Owner-Id":"other-reader"}).status_code,404)
        self.client.post(path+"/regenerate-words")
        self.assertEqual(self.client.post(path+"/vocabulary/rebuild").status_code,409)

    def test_dictionary_survives_deletion_last_source_refresh_and_readdition(self) -> None:
        from models.texts import WordFrequencyRecord
        repo, first, second, german, foreign = self._seed_account_vocabulary()
        # Only the second source owns the legacy definition; the first has none.
        self.assertTrue(self.client.delete(f"/texts/{second.id}").is_success)
        detail = self.client.get("/vocabulary/word?language=French&word=école").json()
        self.assertEqual(detail["translation"], "school")
        self.assertEqual([(row["text_id"], row["count"]) for row in detail["sources"]], [(first.id, 3)])
        page = self.client.get("/vocabulary?language=French&q=école").json()
        self.assertEqual((page["words"][0]["count"], page["words"][0]["text_count"]), (3, 1))
        self.assertEqual(self.client.get(f"/texts/{first.id}").json()["data"]["top_words"][0]["translation"], "school")
        self.assertEqual(self.client.post("/vocabulary/lookup",json={"language":"French","word":"école"}).json()["translation"],"school")
        self.dictionary.translate_word.assert_not_called()
        self.client.delete(f"/texts/{first.id}")
        self.assertEqual(self.client.get("/vocabulary?language=French").json()["total"], 0)
        self.assertEqual(repo.load_definitions(first.owner_id, "French")["école"], "school")
        self.assertNotIn("école", repo.load_definitions(first.owner_id, "German"))
        self.assertEqual(repo.load_definitions(foreign.owner_id, "French")["école"], "Private definition")
        fresh = repo.save_text(text_repository.TextRecord(title="Re-added", language="French", source_text="Une école."))
        assert fresh.id
        repo.save_word_frequencies([WordFrequencyRecord(text_id=fresh.id, word="école", count=1)])
        self.assertEqual(self.client.post(f"/texts/{fresh.id}/vocabulary/rebuild").status_code, 200)
        self.assertEqual(self.client.get("/vocabulary/word?language=French&word=école").json()["translation"], "school")
        self.dictionary.translate_word.assert_not_called()

    def test_dictionary_lookup_is_reused_in_other_texts_without_another_call(self) -> None:
        repo, first, second, _, _ = self._seed_account_vocabulary()
        self.dictionary.translate_word.return_value = "missing"
        response = self.client.post("/vocabulary/lookup",json={"language":"French","word":"manquant"})
        self.assertEqual(response.json()["translation"], "missing")
        self.assertEqual(self.dictionary.translate_word.call_count, 1)
        self.client.delete(f"/texts/{first.id}")
        self.client.delete(f"/texts/{second.id}")
        from models.texts import WordFrequencyRecord
        fresh = repo.save_text(text_repository.TextRecord(title="New",language="French"))
        assert fresh.id
        repo.save_word_frequencies([WordFrequencyRecord(text_id=fresh.id,word="manquant",count=1)])
        result = self.client.post("/vocabulary/lookup",json={"language":"French","word":"manquant"})
        self.assertEqual(result.json()["translation"], "missing")
        self.assertEqual(self.dictionary.translate_word.call_count, 1)
        self.client.post(f"/texts/{fresh.id}/dictionary/repair")
        self.assertEqual(self.dictionary.translate_word.call_count, 1)

    def _seed_account_vocabulary(self):
        from models.texts import WordFrequencyRecord
        repo = text_repository.TextRepository(self.engine)
        first = repo.save_text(text_repository.TextRecord(title="First French", language="French"))
        second = repo.save_text(text_repository.TextRecord(title="Second French", language=" french "))
        german = repo.save_text(text_repository.TextRecord(title="German", language="German"))
        foreign = repo.save_text(text_repository.TextRecord(owner_id="other-reader", title="Private source", language="French"))
        assert first.id and second.id and german.id and foreign.id
        rows = [WordFrequencyRecord(text_id=first.id, word="école", count=2),
                WordFrequencyRecord(text_id=first.id, word="e\u0301cole", count=1),
                WordFrequencyRecord(text_id=second.id, word="école", count=5, translation="school"),
                WordFrequencyRecord(text_id=german.id, word="école", count=90),
                WordFrequencyRecord(text_id=foreign.id, owner_id="other-reader", word="école", count=500, translation="Private definition"),
                WordFrequencyRecord(text_id=first.id, word="manquant", count=1),
                WordFrequencyRecord(text_id=second.id, word="manquant", count=1),
                WordFrequencyRecord(text_id=foreign.id, owner_id="other-reader", word="manquant", count=500),
                *[WordFrequencyRecord(text_id=first.id, word=f"mot{index:02}", count=1) for index in range(60)]]
        repo.save_word_frequencies(rows)
        return repo, first, second, german, foreign

    def test_vocabulary_account_and_text_views_share_counts_beyond_top_15(self) -> None:
        repo, first, second, german, foreign = self._seed_account_vocabulary()
        response = self.client.get("/vocabulary?language=French")
        self.assertEqual(response.status_code, 200, response.text)
        page = response.json()
        self.assertEqual(page["total"], 62)
        self.assertEqual(len(page["words"]), 50)
        self.assertEqual(page["occurrences"], 70)
        self.assertEqual(page["words"][0], {"word":"école", "count":8, "language_count":8, "text_count":2, "translation":"school", "learned":False, "word_kinds":["unclassified"]})
        self.assertEqual(page["languages"], ["French", "German"])
        self.assertEqual({text["id"] for text in page["texts"]}, {first.id, second.id})
        tail = self.client.get("/vocabulary?language=French&offset=50").json()
        self.assertEqual(len(tail["words"]), 12)
        self.assertFalse({w["word"] for w in page["words"]} & {w["word"] for w in tail["words"]})
        local = self.client.get(f"/vocabulary?text_id={first.id}").json()
        self.assertEqual(local["words"][0], {"word":"école", "count":3, "language_count":8, "text_count":2, "translation":"school", "learned":False, "word_kinds":["unclassified"]})
        self.assertEqual(local["total"], 62)
        self.assertEqual(self.client.get(f"/vocabulary?language=German&text_id={first.id}").status_code, 400)
        self.assertEqual(self.client.get(f"/vocabulary?text_id={foreign.id}").status_code, 404)
        self.dictionary.translate_word.assert_not_called()
        self.assertEqual(self.llm.mock_calls, [])
        self.client.delete(f"/texts/{second.id}")
        self.assertEqual(self.client.get("/vocabulary?language=French&q=école").json()["words"][0]["language_count"], 3)

    def test_vocabulary_search_sort_unicode_and_source_links_are_owner_scoped(self) -> None:
        _, first, second, _, _ = self._seed_account_vocabulary()
        page = self.client.get("/vocabulary", params={"language":"french", "q":"E\u0301COLE"}).json()
        self.assertEqual(page["total"], 1)
        detail = self.client.get("/vocabulary/word", params={"language":"French", "word":"e\u0301cole"}).json()
        self.assertEqual(detail["translation"], "school")
        self.assertEqual([(source["text_id"],source["count"]) for source in detail["sources"]], [(second.id,5),(first.id,3)])
        alphabetical = self.client.get("/vocabulary?language=French&sort=alphabetical&limit=100").json()["words"]
        self.assertEqual([w["word"] for w in alphabetical], sorted(w["word"] for w in alphabetical))
        self.assertEqual(self.client.get("/vocabulary/word?language=French&word=absent").status_code, 404)
        self.assertEqual(self.client.get(f"/vocabulary?text_id={first.id}", headers={"X-Owner-Id":"other-reader"}).status_code, 404)
        self.dictionary.translate_word.assert_not_called()

    def test_vocabulary_lookup_reuses_account_language_definition_and_saves_only_missing(self) -> None:
        repo, first, second, _, foreign = self._seed_account_vocabulary()
        cached = self.client.post("/vocabulary/lookup", json={"language":"French", "word":"école"})
        self.assertEqual(cached.json()["translation"], "school")
        self.dictionary.translate_word.assert_not_called()
        self.dictionary.translate_word.return_value = None
        unavailable = self.client.post("/vocabulary/lookup", json={"language":"French", "word":"manquant"})
        self.assertEqual(unavailable.status_code, 200)
        self.assertTrue(unavailable.json()["message"])
        self.dictionary.translate_word.return_value = "missing"
        response = self.client.post("/vocabulary/lookup", json={"language":"French", "word":"manquant"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["translation"], "missing")
        for tid in (first.id,second.id):
            assert tid is not None
            row = next(row for row in repo.load_word_frequencies(tid, first.owner_id) if row.word=="manquant")
            self.assertEqual(row.translation, "missing")
            self.assertEqual(row.count, 1)
        assert foreign.id is not None
        foreign_row = next(row for row in repo.load_word_frequencies(foreign.id, foreign.owner_id) if row.word=="manquant")
        self.assertIsNone(foreign_row.translation)
        self.dictionary.translate_word.reset_mock()
        self.client.post("/vocabulary/lookup", json={"language":"French", "word":"manquant"})
        denied = self.client.post("/vocabulary/lookup", json={"language":"German", "word":"manquant"})
        self.assertEqual(denied.status_code, 404)
        self.dictionary.translate_word.assert_not_called()
        self.assertEqual(self.llm.mock_calls, [])

    def test_vocabulary_empty_account_and_input_validation(self) -> None:
        empty = self.client.get("/vocabulary").json()
        self.assertEqual(empty["words"], [])
        self.assertEqual(empty["languages"], [])
        self.assertEqual(empty["total"], 0)
        self.assertEqual(self.client.get("/vocabulary?language=Unknown").status_code, 400)
        for query in ("limit=101", "offset=-1", "text_id=0", "sort=unsupported"):
            self.assertEqual(self.client.get("/vocabulary?"+query).status_code, 422)
        self.assertEqual(self.client.post("/vocabulary/lookup", json={"language":"French", "word":""}).status_code, 422)

    def test_top_word_selection_agrees_across_display_dictionary_and_drills(self) -> None:
        # Reverse lexical insertion order, >15 tied rows, and an NFC/NFD merge
        # that must happen before limiting. External responses alone are fixtures.
        words = [{"word": "Wort" + chr(65 + index), "count": 1} for index in reversed(range(17))]
        words.extend([{"word": "école", "count": 1}, {"word": "e\u0301cole", "count": 1}])
        paragraphs = [{"index": 0, "sentences": [{"index": 0, "text": "Der Hund spielt."}]}]
        with mock.patch.object(self.preprocessing, "process_text", return_value=(paragraphs, words)):
            text_id = self._upload()
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        expected = ["école", *["Wort" + chr(65 + index) for index in range(14)]]
        self.assertEqual([word["word"] for word in data["top_words"]], expected)
        self.assertEqual(data["top_words"][0]["count"], 2)
        self.assertEqual(self.llm.generate_practice_sentences_async.call_args.args[0], expected)
        self.assertCountEqual([call.args[0] for call in self.dictionary.translate_word.call_args_list], expected)
        self.assertEqual(self.dictionary.translate_word.call_count, 15)
        self.assertTrue(all(word["translation"] for word in data["top_words"]))
        self.dictionary.translate_word.reset_mock()
        self.client.post(f"/texts/{text_id}/dictionary/repair")
        self.dictionary.translate_word.assert_not_called()

    def test_dictionary_repair_preserves_content_progress_and_owner_boundary(self) -> None:
        from models.texts import WordFrequencyRecord
        text_id = self._upload()
        path = f"/texts/{text_id}"
        repo = text_repository.TextRepository(self.engine)
        rows = repo.load_word_frequencies(int(text_id), "owner_local_default")
        displayed = self.client.get(path).json()["data"]["top_words"][0]["word"]
        selected = next(row for row in rows if row.word == displayed)
        selected.translation = None
        repo.update_word_frequency(selected)
        # Model a genuinely missing dictionary entry, not just an empty legacy copy.
        from models.texts import DictionaryEntryRecord
        with sqlmodel.Session(self.engine) as session:
            entry = session.get(DictionaryEntryRecord, (selected.owner_id, "german", displayed))
            assert entry is not None
            session.delete(entry)
            session.commit()
        # Equivalent legacy row also gets repaired, with its own count intact.
        repo.save_word_frequencies([WordFrequencyRecord(
            owner_id=selected.owner_id, text_id=int(text_id), word=selected.word, count=2,
        )])
        self.client.post(path + "/progress", json={"sentence_index": 0})
        before = self.client.get(path).json()["data"]
        jobs_before = [(job.id, job.status, job.attempt_count) for job in self.job_repo.load_jobs_by_text(int(text_id), selected.owner_id)]
        self.dictionary.translate_word.reset_mock()
        self.llm.reset_mock()
        denied = self.client.post(path + "/dictionary/repair", headers={"X-Owner-Id": "another-reader"})
        self.assertEqual(denied.status_code, 404)
        self.dictionary.translate_word.assert_not_called()
        self.assertEqual(self.client.post("/texts/invalid/dictionary/repair").status_code, 400)
        self.dictionary.translate_word.return_value = None
        unavailable = self.client.post(path + "/dictionary/repair")
        self.assertEqual(unavailable.status_code, 200)
        unavailable_data = unavailable.json()["data"]
        self.assertEqual(unavailable_data["readiness"]["dictionary"]["status"], "partial")
        for key in before:
            if key != "readiness":
                self.assertEqual(unavailable_data[key], before[key], key)
        self.dictionary.translate_word.return_value = "Repaired definition"
        response = self.client.post(path + "/dictionary/repair")
        self.assertEqual(response.status_code, 200, response.text)
        after = response.json()["data"]
        for key in before:
            if key != "top_words":
                self.assertEqual(after[key], before[key], key)
        self.assertEqual([(w["word"], w["count"], w["language_count"]) for w in after["top_words"]],
                         [(w["word"], w["count"], w["language_count"]) for w in before["top_words"]])
        self.assertTrue(all(word["translation"] for word in after["top_words"]))
        self.assertEqual([(job.id, job.status, job.attempt_count) for job in self.job_repo.load_jobs_by_text(int(text_id), selected.owner_id)], jobs_before)
        self.assertEqual(self.llm.mock_calls, [])
        self.assertTrue(all(row.translation for row in repo.load_word_frequencies(int(text_id), selected.owner_id) if row.word == displayed))

    def test_late_dictionary_result_cannot_overwrite_definition_or_changed_language(self) -> None:
        from models.texts import WordFrequencyRecord
        repo = text_repository.TextRepository(self.engine)
        record = repo.save_text(text_repository.TextRecord(title="Synthetic", language="German"))
        assert record.id
        repo.save_word_frequencies([WordFrequencyRecord(text_id=record.id, word="Bitte", translation="Saved definition", count=3)])
        repo.fill_missing_word_definition(record.id, record.owner_id, "German", "Bitte", "Late result")
        self.assertEqual(repo.load_word_frequencies(record.id, record.owner_id)[0].translation, "Saved definition")
        row = repo.load_word_frequencies(record.id, record.owner_id)[0]
        row.translation = None
        repo.update_word_frequency(row)
        repo.apply_metadata(record.id, record.owner_id, {"language": "French"})
        repo.fill_missing_word_definition(record.id, record.owner_id, "German", "Bitte", "Wrong language")
        self.assertIsNone(repo.load_word_frequencies(record.id, record.owner_id)[0].translation)
        self.assertEqual(repo.load_word_frequencies(record.id, record.owner_id)[0].count, 3)

    def test_frequency_api_exposes_local_and_account_language_counts(self) -> None:
        owner = "owner_local_default"
        repo = text_repository.TextRepository(self.engine)
        first = repo.save_text(text_repository.TextRecord(owner_id=owner, title="Synthetic count", language="French", status="processed"))
        second = repo.save_text(text_repository.TextRecord(owner_id=owner, title="Synthetic count 2", language="french", status="processed"))
        other_language = repo.save_text(text_repository.TextRecord(owner_id=owner, title="Other language", language="German", status="processed"))
        foreign = repo.save_text(text_repository.TextRecord(owner_id="another-reader", title="Private", language="French", status="processed"))
        assert first.id and second.id and other_language.id and foreign.id
        from models.texts import WordFrequencyRecord
        repo.save_word_frequencies([
            WordFrequencyRecord(owner_id=owner, text_id=first.id, word="école", count=2, translation="school"),
            WordFrequencyRecord(owner_id=owner, text_id=first.id, word="e\u0301cole", count=1),
            WordFrequencyRecord(owner_id=owner, text_id=second.id, word="école", count=5),
            WordFrequencyRecord(owner_id=owner, text_id=other_language.id, word="école", count=50),
            WordFrequencyRecord(owner_id="another-reader", text_id=foreign.id, word="école", count=500),
        ])
        path = f"/texts/{first.id}"
        word = self.client.get(path).json()["data"]["top_words"][0]
        self.assertEqual(word, {"word": "école", "translation": "school", "count": 3, "language_count": 8})
        self.assertEqual(len(self.client.get(path).json()["data"]["top_words"]), 1)
        self.client.delete(f"/texts/{second.id}")
        self.assertEqual(self.client.get(path).json()["data"]["top_words"][0]["language_count"], 3)
        self.assertEqual(self.client.get(path, headers={"X-Owner-Id": "another-reader"}).status_code, 404)

    def test_upload_processing_practice_progress_and_crud(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["total_sentences"], 2)

        # Verify durable background job was created and marked completed
        jobs = self.job_repo.load_jobs_by_text(int(text_id), "owner_local_default")
        jobs = [job for job in jobs if job.task_type == "process_text"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].task_type, "process_text")
        self.assertEqual(jobs[0].status, "completed")
        self.assertTrue(data["original_paragraphs"][0]["sentences"][0][
            "translation"
        ])
        self.assertEqual(len(data["practice_sentences"]), 1)
        self.assertTrue(data["top_words"][0]["translation"])

        for index, completed in ((0, 1), (0, 1), (1, 2)):
            response = self.client.post(
                f"{path}/progress", json={"sentence_index": index}
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["completed_sentences"], completed)
        titles = self.client.get("/texts/titles").json()["titles"]
        self.assertEqual(titles[0]["completed_sentences"], 2)

        response = self.client.patch(path, json={"category": "Test", "author": "Test author"})
        self.assertEqual(response.json()["data"]["category"], "Test")
        titles = self.client.get("/texts/titles").json()["titles"]
        self.assertEqual(titles[0]["author"], "Test author")
        self.assertEqual(titles[0]["category"], "Test")
        response = self.client.post(f"{path}/reset")
        self.assertEqual(response.json()["completed_sentences"], 0)
        response = self.client.post(f"{path}/regenerate-words")
        self.assertEqual(response.status_code, 200, response.text)
        self.worker.process_one_job()
        self.assertEqual(self.client.get(path).json()["data"]["status"],
                         "processed")

        self.assertEqual(self.client.delete(path).status_code, 200)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/texts/titles").json()["titles"], [])

    def test_absent_inferred_metadata_is_stored_as_null(self) -> None:
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(
            title="Test garden", language="German", difficulty_level="A1",
            author=" None ", category="null",
        )
        text_id = self._upload()
        with sqlmodel.Session(self.engine) as session:
            record = session.get(text_repository.TextRecord, int(text_id))
            assert record is not None
            self.assertIsNone(record.author)
            self.assertIsNone(record.category)
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertIsNone(data["author"])
        self.assertIsNone(data["category"])

    def test_legacy_null_metadata_readback_and_explicit_clearing(self) -> None:
        text_id = self._upload()
        with sqlmodel.Session(self.engine) as session:
            record = session.get(text_repository.TextRecord, int(text_id))
            assert record is not None
            record.author, record.category = "undefined", "null"
            session.add(record)
            session.commit()
        for data in (
            self.client.get(f"/texts/{text_id}").json()["data"],
            self.client.get("/texts/titles").json()["titles"][0],
            self.client.get("/texts").json()["data"][0],
        ):
            self.assertIsNone(data["author"])
            self.assertIsNone(data["category"])
        path = f"/texts/{text_id}"
        response = self.client.patch(path, json={"author": "Anna Null", "category": "Null hypothesis"})
        self.assertEqual(response.status_code, 200)
        self.client.patch(path, json={"title": "Edited"})
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["author"], "Anna Null")
        self.assertEqual(data["category"], "Null hypothesis")
        invalid = self.client.patch(path, json={"category": 123})
        self.assertEqual(invalid.status_code, 422)
        for value in ("", " null ", "NONE", "undefined", None):
            with self.subTest(value=value):
                self.client.patch(path, json={"author": "Anna", "category": "Story"})
                response = self.client.patch(path, json={"author": value, "category": value})
                self.assertEqual(response.status_code, 200)
                with sqlmodel.Session(self.engine) as session:
                    record = session.get(text_repository.TextRecord, int(text_id))
                    assert record is not None
                    self.assertIsNone(record.author)
                    self.assertIsNone(record.category)

    def test_placeholder_upload_metadata_remains_eligible_for_inference(self) -> None:
        response = self.client.post("/texts", json={
            "text": "Hallo Welt.", "language": "German",
            "author": "null", "category": " undefined ",
        })
        self.assertEqual(response.status_code, 200)
        text_id = response.json()["id"]
        with sqlmodel.Session(self.engine) as session:
            record = session.get(text_repository.TextRecord, text_id)
            assert record is not None
            self.assertIsNone(record.category)
            self.assertIn("category", (record.intake_options or {})["missing_metadata"])
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(
            title="Garden", language="German", difficulty_level="A1",
            author="Inferred author", category="Story",
        )
        # Explicitly clearing author must still beat later inference.
        self.client.patch(f"/texts/{text_id}", json={"author": None})
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertIsNone(data["author"])
        self.assertEqual(data["category"], "Story")

    def test_failed_translation_is_visible_and_retry_preserves_original(self) -> None:
        self.llm.translate_sentence_async.side_effect = RuntimeError("Provider unavailable")
        text_id = self._upload()
        path = f"/texts/{text_id}"
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["enrichment_stage"], "failed")
        self.assertIn("could not be translated", data["error_message"])
        self.assertEqual(data["total_sentences"], 2)
        self.llm.generate_practice_sentences_async.assert_not_called()

        self.llm.translate_sentence_async.side_effect = None
        self.assertEqual(self.client.post(f"{path}/retry").status_code, 200)
        self.worker.process_one_job()
        self.assertEqual(self.client.get(path).json()["data"]["status"], "processed")

    def test_failed_practice_generation_is_not_reported_as_completed(self) -> None:
        self.llm.generate_practice_sentences_async.side_effect = RuntimeError("Provider unavailable")
        text_id = self._upload()
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertIn("could not be generated", data["readiness"]["exercises"]["error"])
        self.assertTrue(data["original_paragraphs"][0]["sentences"][0]["translation"])
        self.assertEqual(data["readiness"]["exercises"]["status"], "failed")
        self.assertEqual(data["readiness"]["translations"], "ready")

    def test_drill_budget_failure_preserves_old_data_and_explains_limit(self) -> None:
        from pydantic_ai.exceptions import ModelHTTPError
        text_id = self._upload()
        path = f"/texts/{text_id}"
        before = self.client.get(path).json()["data"]
        self.llm.generate_practice_sentences_async.side_effect = ModelHTTPError(
            status_code=402, model_name="synthetic", body={"error": {
                "type": "typeandlearn_policy", "code": "daily_token_limit", "used": 45566,
                "pending": 0, "required": 6000, "limit": 50000, "reset_at": 1792627200,
                "message": "PRIVATE SOURCE AND API KEY MUST NEVER APPEAR",
            }},
        )
        self.assertEqual(self.client.post(path + "/regenerate-words").status_code, 200)
        self.worker.process_one_job()
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertIn("remaining daily AI token allowance", data["readiness"]["exercises"]["error"])
        self.assertIn("45,566", data["readiness"]["exercises"]["error"])
        self.assertIn("50,000", data["readiness"]["exercises"]["error"])
        self.assertIn("2026-10-22 00:00 UTC", data["readiness"]["exercises"]["error"])
        self.assertNotIn("PRIVATE", data["readiness"]["exercises"]["error"])
        self.assertEqual(data["original_paragraphs"], before["original_paragraphs"])
        self.assertEqual(data["practice_sentences"], before["practice_sentences"])
        titles = self.client.get("/texts/titles").json()["titles"]
        self.assertIsNone(titles[0]["error_message"])

    def test_translation_validation_and_auth_failures_keep_safe_actionable_reasons(self) -> None:
        from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
        for failure, expected in (
            (UnexpectedModelBehavior("PRIVATE source content"), "response validation"),
            (ModelHTTPError(status_code=401, model_name="synthetic", body={"error": {"message": "PRIVATE key"}}), "credentials"),
        ):
            with self.subTest(expected=expected):
                self.llm.translate_sentence_async.side_effect = failure
                self._upload()
                data = self.client.get("/texts").json()["data"][-1]
                self.assertEqual(data["status"], "failed")
                self.assertIn(expected, data["error_message"])
                self.assertNotIn("PRIVATE", data["error_message"])
                self.assertEqual(data["total_sentences"], 2)
                self.assertTrue(data["source_text"])
                self.client.delete(f"/texts/{data['id']}")

    def test_intake_without_provider_requires_explicit_language(self) -> None:
        self.llm.extract_metadata.side_effect = RuntimeError("No provider configured")
        self.llm.is_configured = False
        response = self.client.post("/texts", json={"text": "Hallo Welt."})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Choose German", response.json()["detail"])
        self.assertEqual(self.client.get("/texts/titles").json()["titles"], [])
        response = self.client.post("/texts", json={"text": "Hallo Welt.", "language": "german"})
        self.assertEqual(response.status_code, 200)
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        self.assertEqual(data["language"], "German")

    def test_progress_rejects_invalid_indices_and_exposes_resume_positions(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"
        for invalid_index in (-1, 2, 100):
            self.assertEqual(self.client.post(f"{path}/progress", json={"sentence_index": invalid_index}).status_code, 400)
        self.client.post(f"{path}/progress", json={"sentence_index": 1})
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["completed_sentences"], 1)
        self.assertEqual(data["completed_sentence_indices"], [1])

    def test_terminal_status_overrides_stale_enrichment_stage(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"

        # Simulate legacy rows whose stage stayed "queued" after processing
        repository = text_repository.TextRepository(self.engine)
        record = repository.load_one_text(int(text_id), "owner_local_default")
        assert record is not None
        record.enrichment_stage = "queued"
        repository.update_text(record)

        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["enrichment_stage"], "completed")

        titles = self.client.get("/texts/titles").json()["titles"]
        self.assertEqual(titles[0]["enrichment_stage"], "completed")

    def test_upload_infers_all_metadata_when_client_provides_only_text(self) -> None:
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(
            title="Inferred title",
            difficulty_level="B1",
            language="French",
            author="Inferred author",
            category="Fairy Tale",
        )
        response = self.client.post("/texts", json={
            "text": "Le petit chat dort. Il rêve.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.worker.process_one_job()

        text_id = self.client.get("/texts/titles").json()["titles"][0]["id"]
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual(data["language"], "French")
        self.assertEqual(data["title"], "Inferred title")
        self.assertEqual(data["difficulty_level"], "B1")
        self.assertEqual(data["author"], "Inferred author")
        self.assertEqual(data["category"], "Fairy Tale")

    def test_client_provided_metadata_wins_over_inference(self) -> None:
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(
            title="Inferred title",
            difficulty_level="B1",
            language="French",
            author="Inferred author",
            category="Inferred category",
        )
        response = self.client.post("/texts", json={
            "text": "Der Hund läuft.",
            "language": "German",
            "title": "Client title",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.worker.process_one_job()

        text_id = self.client.get("/texts/titles").json()["titles"][0]["id"]
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual(data["language"], "German")
        self.assertEqual(data["title"], "Client title")
        self.assertEqual(data["difficulty_level"], "B1")
        self.assertEqual(data["author"], "Inferred author")
        self.assertEqual(data["category"], "Inferred category")

    def test_upload_response_includes_text_id(self) -> None:
        response = self.client.post("/texts", json={
            "text": "Der Hund läuft.",
            "language": "German",
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertIsInstance(payload["id"], int)
        titles = self.client.get("/texts/titles").json()["titles"]
        self.assertEqual(str(payload["id"]), titles[0]["id"])

    def test_patch_updates_title(self) -> None:
        text_id = self._upload()
        response = self.client.patch(
            f"/texts/{text_id}", json={"title": "Renamed by user"}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["title"], "Renamed by user")

    def test_missing_model_is_async_actionable_failure_with_source_saved(self) -> None:
        with mock.patch.object(preprocessing_service.spacy, "load", side_effect=OSError("missing")):
            response = self.client.post("/texts", json={"text": "Der Hund läuft.", "language": "German"})
            self.assertEqual(response.status_code, 200)
            self.worker.process_one_job()
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        self.assertEqual(data["status"], "failed")
        self.assertIn("npm run bootstrap", data["error_message"])
        self.assertEqual(data["source_text"], "Der Hund läuft.")
        self.assertEqual(data["original_paragraphs"], [])
        # A later retry with the restored model prepares the original source.
        self.client.post(f"/texts/{response.json()['id']}/retry")
        self.worker.process_one_job()
        self.assertEqual(self.client.get(f"/texts/{response.json()['id']}").json()["data"]["status"], "processed")

    def test_regeneration_missing_model_preserves_original_and_saved_practice(self) -> None:
        text_id = self._upload()
        path = f"/texts/{text_id}"
        before = self.client.get(path).json()["data"]
        with mock.patch.object(self.preprocessing, "process_text", side_effect=preprocessing_service.MissingLanguageModelError("Run `npm run bootstrap`")):
            response = self.client.post(f"{path}/regenerate-words")
            self.assertEqual(response.status_code, 200)
            self.worker.process_one_job()
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["status"], "failed")
        for key in ("original_paragraphs", "practice_sentences", "top_words", "source_text"):
            self.assertEqual(data[key], before[key])
        self.assertIn("npm run bootstrap", data["error_message"])

    def test_semantic_quality_failure_preserves_saved_drills_and_originals(self):
        from schemas.quality import LearningQualityError
        text_id = self._upload()
        path = f"/texts/{text_id}"
        before = self.client.get(path).json()["data"]
        context = self.llm.generate_practice_sentences_async.call_args.kwargs["learning_context"]
        self.assertEqual(context["target_reading_level"], "A1")
        self.assertIn("Der kleine Hund", context["source"]["text"])
        self.assertIn({"words": ["Hund"], "meaning": "dog"}, context["lexical_units"])
        self.llm.generate_practice_sentences_async.side_effect = LearningQualityError("PRIVATE rejected content")
        self.assertEqual(self.client.post(path + "/regenerate-words").status_code, 200)
        self.worker.process_one_job()
        after = self.client.get(path).json()["data"]
        self.assertEqual(after["status"], "processed")
        self.assertIn("learning-quality review", after["readiness"]["exercises"]["error"])
        self.assertNotIn("PRIVATE", after["readiness"]["exercises"]["error"])
        self.assertEqual(after["original_paragraphs"], before["original_paragraphs"])
        self.assertEqual(after["practice_sentences"], before["practice_sentences"])

    def test_waiting_request_active_check_detects_deleted_text_and_clears_context(self):
        from core.llm_context import llm_check_active
        from repositories.job_repository import LeaseLostError
        service = self.worker.text_service
        record = service.upload("Der Hund läuft.", "owner_local_default", language="German")
        assert record.id is not None
        def process(*args, **kwargs):
            check = llm_check_active.get()
            assert check is not None
            check()
            service.delete(str(record.id), record.owner_id)
            with self.assertRaises(LeaseLostError):
                check()
        with mock.patch.object(service, "_process_pending_text", side_effect=process):
            service.process_pending_text(record.id, record.owner_id)
        self.assertIsNone(llm_check_active.get())
        self.assertEqual(self.client.get("/texts/titles").json()["titles"], [])

    def test_capacity_status_tracks_multiple_waiters_and_restores_stage(self):
        from core.llm_context import llm_capacity_wait
        service = self.worker.text_service
        record = service.upload("Der Hund läuft.", "owner_local_default", language="German")
        text_id = record.id
        assert text_id is not None
        repo = service._repository
        repo.update_processing_state(text_id, record.owner_id, "processing", "translating")
        lease = mock.Mock()
        def process(*args, **kwargs):
            callback = llm_capacity_wait.get()
            assert callback is not None
            callback(True)
            callback(True)
            callback(False)
            current = repo.load_one_text(text_id, record.owner_id)
            assert current is not None
            self.assertEqual(current.enrichment_stage, "waiting_for_capacity")
            callback(False)
            current = repo.load_one_text(text_id, record.owner_id)
            assert current is not None
            self.assertEqual(current.enrichment_stage, "translating")
        with mock.patch.object(service, "_process_pending_text", side_effect=process):
            service.process_pending_text(text_id, record.owner_id, ensure_lease=lease)
        self.assertIsNone(llm_capacity_wait.get())
        self.assertEqual(lease.call_count, 4)


    def test_new_intake_excludes_headers_from_practice_words_and_drill_context(self):
        source = "Die kleine Reise\nEmilie Hartmann (1800–1870)\n\nDer Hund schläft. Die Sonne scheint."
        response = self.client.post("/texts", json={"text": source})
        text_id = response.json()["id"]
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual((data["title"], data["author"]), ("Die kleine Reise", "Emilie Hartmann"))
        self.assertEqual(data["source_text"], source)
        sentences = [s["text"] for p in data["original_paragraphs"] for s in p["sentences"]]
        self.assertEqual(sentences, ["Der Hund schläft.", "Die Sonne scheint."])
        self.assertEqual(data["total_sentences"], 2)
        self.assertFalse(any(w["word"] in {"Emilie", "Hartmann", "Reise"} for w in data["top_words"]))
        self.assertEqual(self.llm.extract_metadata.call_args.args[0], source)
        context = self.llm.generate_practice_sentences_async.call_args.kwargs["learning_context"]
        self.assertEqual(context["source"]["text"], "Der Hund schläft. Die Sonne scheint.")
        self.assertTrue(all("Hartmann" not in call.kwargs["target_sentence"] for call in self.llm.translate_sentence_async.call_args_list))
        self.client.post(f"/texts/{text_id}/progress", json={"sentence_index": 0})
        before_ids = [s.id for s in app_state.text_service._repository.load_sentences(text_id, "owner_local_default")]
        self.client.post(f"/texts/{text_id}/regenerate-words")
        self.worker.process_one_job()
        after = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertEqual(after["source_text"], source)
        self.assertEqual(after["completed_sentence_indices"], [0])
        self.assertEqual([s.id for s in app_state.text_service._repository.load_sentences(text_id, "owner_local_default")], before_ids)
        self.assertEqual(after["original_paragraphs"], data["original_paragraphs"])
        self.assertFalse(any(w["word"] in {"Emilie", "Hartmann", "Reise"} for w in after["top_words"]))

    def test_confirmed_title_only_is_removed_but_movement_heading_is_kept(self):
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(title="Canto della sera", language="Italian",
            difficulty_level="A2", header_lines=["Canto della sera"])
        source = "Canto della sera\n\nAdagio\nIl cielo è chiaro."
        response = self.client.post("/texts", json={"text": source, "language": "Italian"})
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        joined = " ".join(s["text"] for p in data["original_paragraphs"] for s in p["sentences"])
        self.assertNotIn("Canto della sera", joined)
        self.assertIn("Adagio", joined)
        self.assertEqual(data["source_text"], source)

    def test_descriptive_title_does_not_remove_opening_verse_without_confirmation(self):
        self.llm.extract_metadata.return_value = schemas.GeneratedMetadata(title="Der Morgen", language="German", difficulty_level="A1")
        source = "Der Morgen\n\nDie Sonne scheint."
        response = self.client.post("/texts", json={"text": source, "language": "German"})
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["text"], "Der Morgen")

    def test_ambiguous_headers_are_decided_before_sentences_and_explicit_edits_win(self):
        started, release = threading.Event(), threading.Event()
        def metadata(*args, **kwargs):
            started.set()
            release.wait(10)
            return schemas.GeneratedMetadata(title="Le jardin", language="French", difficulty_level="A1", header_lines=["Le jardin"])
        self.llm.extract_metadata.side_effect = metadata
        response = self.client.post("/texts", json={"text": "Le jardin\n\nLe chat dort.", "language": "French"})
        path = f"/texts/{response.json()['id']}"
        thread = threading.Thread(target=self.worker.process_one_job)
        thread.start()
        try:
            self.assertTrue(started.wait(10))
            self.assertEqual(self.client.get(path).json()["data"]["original_paragraphs"], [])
            self.client.patch(path, json={"title": "My title"})
        finally:
            release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        data = self.client.get(path).json()["data"]
        self.assertEqual(data["title"], "My title")
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["text"], "Le chat dort.")

    def test_legacy_intake_is_not_resegmented_by_new_header_policy(self):
        source = "Alte Reise\nAnna Keller (1800–1870)\n\nDer Hund schläft."
        response = self.client.post("/texts", json={"text": source, "language": "German"})
        text_id = response.json()["id"]
        repo = app_state.text_service._repository
        record = repo.load_one_text(text_id, "owner_local_default")
        assert record is not None
        options = dict(record.intake_options or {})
        options.pop("header_policy")
        record.intake_options = options
        repo.update_text(record)
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{text_id}").json()["data"]
        self.assertIn("Anna Keller", data["original_paragraphs"][0]["sentences"][0]["text"])
        self.assertEqual(data["source_text"], source)

    def test_clear_headers_are_removed_offline_without_losing_the_source(self):
        self.llm.is_configured = False
        self.llm.extract_metadata.side_effect = RuntimeError("Offline")
        source = "Titel: Der Garten\nAutor: Anna Keller\n\nDer Hund schläft."
        response = self.client.post("/texts", json={"text": source, "language": "German"})
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{response.json()['id']}").json()["data"]
        self.assertEqual(data["source_text"], source)
        self.assertEqual((data["title"], data["author"]), ("Der Garten", "Anna Keller"))
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["text"], "Der Hund schläft.")
        self.llm.translate_sentence_async.assert_not_called()


if __name__ == "__main__":
    unittest.main()
