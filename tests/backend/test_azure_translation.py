"""Azure raw response, safe grouping, quota and application persistence regressions."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import httpx
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlmodel import SQLModel, Session, create_engine, select

import test_text_api as api_fixtures
from core.settings import Settings
from models.providers import ProviderCallRecord
from models.llm_logs import LlmLogRecord
from repositories.cache_repository import CacheRepository
from schemas.texts import PracticeSentencesResponse, HintGroup
from services.azure_alignment import make_hints, TranslationNeedsReview
from services.azure_translation_service import AzureTranslationService
from services.german_chunks import GermanChunker
from services.provider_governor import ProviderGovernor, ProviderBudgetExceeded
from services.hint_validation import normalize_hints, source_tokens

CASES = json.loads((Path(__file__).parents[1] / "fixtures/azure-alignment.json").read_text())


def config(**kwargs):
    return Settings(azure_translator_key=SecretStr("sentinel-key"), azure_translator_region="eastus",
                    azure_translator_endpoint="https://api.cognitive.microsofttranslator.com", **kwargs)


def response_for(source):
    case = next(c for c in CASES if c["source"] == source)
    return httpx.Response(200, headers={"X-metered-usage": str(len(source))}, json=[{"translations": [
        {"to": "en", "text": case["translation"], "alignment": {"proj": case["projection"]}}]}])


class AzureAlignmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunker = GermanChunker()

    def test_recorded_missing_in_broadens_phrase_without_losing_english(self):
        case = CASES[0]
        hints, mode = make_hints(self.chunker.parse(case["source"]), case["translation"], case["projection"])
        self.assertEqual(mode, "aligned")
        group = next(h for h in hints if "Unternehmen" in h.words)
        self.assertIn("Welt", group.words)
        self.assertEqual(group.hint, "of the most important and valuable companies in the world")
        self.assertEqual(next(h.hint for h in hints if h.words == ["eine", "Affäre"]), "an affair")
        self.assertEqual(next(h.hint for h in hints if h.words == ["hatte"]), "had")
        normalize_hints(case["source"], hints, require_group_reasons=False)

    def test_recorded_separable_verb_keeps_local_reference(self):
        case = CASES[1]
        hints, mode = make_hints(self.chunker.parse(case["source"]), case["translation"], case["projection"])
        self.assertEqual(mode, "aligned")
        self.assertEqual(next(h.hint for h in hints if h.words == ["Sie"]), "She")
        self.assertEqual(next(h.hint for h in hints if h.words == ["bringt", "mit"]), "will bring")

    def test_literal_known_idiom_requires_review(self):
        case = CASES[2]
        with self.assertRaises(TranslationNeedsReview):
            make_hints(self.chunker.parse(case["source"]), case["translation"], case["projection"])

    def test_empty_alignment_marks_chunks_unavailable_without_faking_a_hint(self):
        case = CASES[1]
        hints, mode = make_hints(self.chunker.parse(case["source"]), case["translation"], "")
        self.assertEqual(mode, "unavailable")
        self.assertGreater(len(hints), 1)
        self.assertTrue(all(not h.available and h.hint == "" for h in hints))
        normalize_hints(case["source"], hints, require_group_reasons=False)
        with self.assertRaises(ValueError):
            normalize_hints(case["source"], hints)

    def test_second_sentence_retains_phrases_when_two_words_have_no_alignment(self):
        case = CASES[3]
        hints, mode = make_hints(self.chunker.parse(case["source"]), case["translation"], case["projection"])
        self.assertEqual(mode, "partial")
        self.assertEqual(len(hints), 12)
        self.assertEqual(sum(h.available for h in hints), 10)
        self.assertEqual([h.words for h in hints if not h.available], [["das"], ["gleich"]])
        self.assertTrue(all(not h.hint for h in hints if not h.available))
        self.assertEqual(next(h.hint for h in hints if h.words == ["wissen", "sollt"]), "should know")
        self.assertEqual(next(h.hint for h in hints if "rund" in h.words), "surrounding the AI chip manufacturer Nvidia")
        self.assertFalse(any(h.hint == case["translation"] for h in hints))
        normalize_hints(case["source"], hints, require_group_reasons=False)

    def test_occurrence_indices_survive_saved_hint_serialization(self):
        from schemas.texts import HintGroup
        case = CASES[1]
        hints, _ = make_hints(self.chunker.parse(case["source"]), case["translation"], case["projection"])
        verb = next(h for h in hints if h.words == ["bringt", "mit"])
        self.assertEqual(verb.source_indices, [1, 7])
        self.assertEqual(HintGroup.model_validate(verb.model_dump()).source_indices, [1, 7])
        self.assertNotIn("source_indices", HintGroup(words=["ein"], hint="a").model_dump())


class AzureServiceTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(f"sqlite:///{directory}/test.sqlite", connect_args={"check_same_thread": False})
        SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.requests = []

    def service(self, handler=None, **kwargs):
        def handle(request):
            self.requests.append(request)
            self.assertEqual(request.headers["Ocp-Apim-Subscription-Key"], "sentinel-key")
            self.assertNotIn("sentinel-key", str(request.url))
            self.assertEqual(request.url.params["includeAlignment"], "true")
            self.assertNotIn("context", request.url.params)
            return handler(request) if handler else response_for(json.loads(request.content)[0]["Text"])
        settings = config(**kwargs)
        return AzureTranslationService(settings, ProviderGovernor(self.engine, settings), CacheRepository(self.engine),
                                       transport=httpx.MockTransport(handle))

    def test_translation_hints_cache_and_character_accounting(self):
        service = self.service()
        async def run():
            a = await service.translate_text_async("", "unused neighboring context", CASES[0]["source"])
            b = await service.translate_text_async("other title", "other context", CASES[0]["source"])
            self.assertEqual(a.translation, b.translation)
            self.assertEqual(a.translation_hints, b.translation_hints)
            return a
        result = asyncio.run(run())
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(getattr(result, "provider"), "azure")
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual(len(calls), 1)
            self.assertEqual((calls[0].tokens, calls[0].characters, calls[0].metered_characters), (0, len(CASES[0]["source"]), len(CASES[0]["source"])))
            log = session.exec(select(LlmLogRecord)).one()
            self.assertNotIn("sentinel-key", log.request_body)
            self.assertEqual(log.provider, "azure")

    def test_concurrent_identical_sentences_share_one_request(self):
        service = self.service()
        async def run():
            return await asyncio.gather(*(service.translate_text_async("", "", CASES[0]["source"]) for _ in range(3)))
        results = asyncio.run(run())
        self.assertEqual(len(self.requests), 1)
        self.assertTrue(all(r.translation == results[0].translation for r in results))

    def test_bad_idiom_is_cached_as_raw_evidence_not_applied_or_resent(self):
        service = self.service()
        for _ in range(2):
            with self.assertRaises(TranslationNeedsReview):
                asyncio.run(service.translate_text_async("", "", CASES[2]["source"]))
        self.assertEqual(len(self.requests), 1)

    def test_unknown_timeout_retains_reservation_and_blocks_automatic_replay(self):
        def timeout(request):
            raise httpx.ReadTimeout("timeout", request=request)
        service = self.service(timeout)
        with self.assertRaises(httpx.ReadTimeout):
            asyncio.run(service.translate_text_async("", "", CASES[0]["source"]))
        with self.assertRaises(ProviderBudgetExceeded):
            asyncio.run(service.translate_text_async("", "", CASES[0]["source"]))
        self.assertEqual(len(self.requests), 1)
        with Session(self.engine) as session:
            self.assertEqual(session.exec(select(ProviderCallRecord)).one().status, "unknown")

    def test_monthly_budget_is_global_and_reserved_before_network(self):
        settings = config(azure_monthly_character_limit=10)
        governor = ProviderGovernor(self.engine, settings)
        governor.reserve_characters("owner-a", 6, "a")
        with self.assertRaises(ProviderBudgetExceeded):
            governor.reserve_characters("owner-b", 6, "b")

    def test_malformed_alignment_uses_translation_without_another_call(self):
        def malformed(request):
            response = response_for(json.loads(request.content)[0]["Text"])
            raw = response.json()
            raw[0]["translations"][0]["alignment"]["proj"] = "bad"
            return httpx.Response(200, json=raw)
        service = self.service(malformed)
        result = asyncio.run(service.translate_text_async("", "", CASES[0]["source"]))
        self.assertEqual(getattr(result, "annotation_mode"), "unavailable")
        self.assertTrue(all(not h.available for h in result.translation_hints))
        self.assertEqual(len(self.requests), 1)

    def test_astral_source_or_target_keeps_translation_and_replays_without_parser(self):
        for source, target in [("Hallo Welt 😀.", "Hello world 😀."), ("Hallo Welt.", "Hello world 😀.")]:
            with self.subTest(source=source):
                service = self.service(lambda _: httpx.Response(200, json=[{"translations": [
                    {"to": "en", "text": target, "alignment": {"proj": "0:4-0:4"}}]}]))
                with mock.patch.object(service.chunker, "parse", side_effect=AssertionError("Must not interpret astral offsets")):
                    first = asyncio.run(service.translate_text_async("", "", source))
                    second = asyncio.run(service.translate_text_async("", "", source))
                self.assertEqual(first.translation, target)
                self.assertEqual(first.alignment_metadata, second.alignment_metadata)
                assert first.alignment_metadata is not None
                self.assertEqual(first.alignment_metadata.review_reason, "unsupported_unicode_offsets")
                self.assertEqual(first.alignment_metadata.mode, "unavailable")
                self.assertIsNone(first.alignment_metadata.target_coverage)
                self.assertTrue(all(not h.available for h in first.translation_hints))
        self.assertEqual(len(self.requests), 2)

    def test_local_parser_failure_does_not_lose_translation(self):
        service = self.service()
        with mock.patch.object(service.chunker, "parse", side_effect=RuntimeError("private parser text")):
            result = asyncio.run(service.translate_text_async("", "", CASES[0]["source"]))
        self.assertEqual(result.translation, CASES[0]["translation"])
        assert result.alignment_metadata is not None
        self.assertEqual(result.alignment_metadata.review_reason, "alignment_derivation_failed")
        self.assertNotIn("private", result.model_dump_json())
        self.assertEqual(len(self.requests), 1)

    def test_cached_translation_replays_without_key_or_current_request_allowance(self):
        service = self.service()
        source = CASES[0]["source"]
        first = asyncio.run(service.translate_text_async("", "", source))
        service.is_configured = False
        service.settings.azure_request_character_limit = 1
        replay = asyncio.run(service.translate_text_async("", "", source))
        self.assertEqual(replay.translation, first.translation)
        self.assertEqual(len(self.requests), 1)

    def test_request_limit_prevents_network(self):
        service = self.service(azure_request_character_limit=10)
        with self.assertRaises(ProviderBudgetExceeded) as caught:
            asyncio.run(service.translate_text_async("", "", CASES[0]["source"]))
        self.assertEqual(caught.exception.details["code"], "provider_request_capacity")
        self.assertEqual(self.requests, [])

    def test_http_auth_failure_is_redacted_and_not_retried_by_client(self):
        from pydantic_ai.exceptions import ModelHTTPError
        service = self.service(lambda _: httpx.Response(403, json={"error": "sentinel-key"}))
        with self.assertRaises(ModelHTTPError) as caught:
            asyncio.run(service.translate_text_async("", "", CASES[0]["source"]))
        self.assertNotIn("sentinel-key", str(caught.exception))
        self.assertEqual(len(self.requests), 1)


class AzurePipelineTests(unittest.TestCase):
    setUp = api_fixtures.TextApiTests.setUp
    llm: mock.Mock
    client: api_fixtures.testclient.TestClient
    worker: api_fixtures.Worker
    engine: Engine
    job_repo: api_fixtures.job_repository.JobRepository

    def enable_azure(self):
        self.requests = []
        def handle(request):
            self.requests.append(request)
            return response_for(json.loads(request.content)[0]["Text"])
        settings = config()
        azure = AzureTranslationService(settings, ProviderGovernor(self.engine, settings), CacheRepository(self.engine),
                                        transport=httpx.MockTransport(handle))
        self.worker.text_service._translation_engine = azure
        self.llm.generate_practice_sentences_async.return_value = PracticeSentencesResponse(sentences=[])
        return azure

    def upload(self, source):
        response = self.client.post("/texts", json={"text": source, "title": "Azure fixture", "author": "Test", "language": "German", "difficulty_level": "A1"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def test_real_worker_saves_azure_translation_before_independent_semantic_hints(self):
        self.enable_azure()
        ident = self.upload(CASES[0]["source"])
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(data["status"], "processed")
        sentence = data["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(sentence["translation"], CASES[0]["translation"])
        self.assertEqual(sentence["translation_hints"], [])
        self.assertEqual(sentence["hint_status"], "queued")
        self.llm.translate_text_async.assert_not_awaited()
        self.llm.generate_hints_async.assert_not_called()
        self.assertEqual(len(self.requests), 1)
        self.llm.generate_hints_async = mock.AsyncMock(return_value=[
            HintGroup(
                words=source_tokens(CASES[0]["source"]),
                hint="A semantic teaching gloss", kind="group")])
        self.assertTrue(self.worker.process_one_job())
        after = self.client.get(f"/texts/{ident}").json()["data"]["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(after["hint_status"], "ready")
        self.assertEqual(after["alignment_metadata"]["derivation_version"], "semantic-hints-v1")
        self.assertEqual(after["alignment_metadata"]["raw_projection"], CASES[0]["projection"])
        self.assertEqual(len(self.requests), 1)

    def test_unmapped_target_word_stays_partial_after_save_and_readback(self):
        azure = self.enable_azure()
        azure.transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[{"translations": [
            {"to": "en", "text": "Well hello world.", "alignment": {"proj": "0:4-5:9 6:9-11:15"}}]}]))
        ident = self.upload("Hallo Welt.")
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        sentence = data["original_paragraphs"][0]["sentences"][0]
        self.assertTrue(all(h.get("available", True) for h in sentence["translation_hints"]))
        self.assertEqual(sentence["translation_hints"], [])
        self.assertEqual(sentence["hint_status"], "queued")
        self.assertEqual(sentence["alignment_metadata"]["mode"], "unavailable")
        self.assertEqual(sentence["alignment_metadata"]["source_coverage"], 1)
        self.assertLess(sentence["alignment_metadata"]["target_coverage"], 1)
        self.assertEqual(sentence["alignment_metadata"]["raw_projection"], "0:4-5:9 6:9-11:15")
        self.assertEqual(data["readiness"]["translations"], "ready")
        self.assertEqual(data["readiness"]["hints"], "pending")

    def test_exercise_and_dictionary_failure_do_not_fail_originals_or_retry_translation(self):
        self.enable_azure()
        self.llm.generate_practice_sentences_async.side_effect = RuntimeError("PRIVATE outage")
        dictionary = self.enterContext(mock.patch.object(self.worker.text_service._dictionary, "translate_word", side_effect=RuntimeError("PRIVATE dictionary")))
        ident = self.upload(CASES[0]["source"])
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(data["readiness"]["translations"], "ready")
        self.assertEqual(data["readiness"]["exercises"]["status"], "failed")
        self.assertEqual(data["readiness"]["dictionary"]["status"], "failed")
        self.assertIsNone(data["error_message"])
        self.assertNotIn("PRIVATE", json.dumps(data))
        self.assertEqual(len(self.requests), 1)
        jobs = self.job_repo.load_jobs_by_text(ident, "owner_local_default")
        self.assertEqual(jobs[0].status, "completed")
        before = data["original_paragraphs"]
        self.llm.generate_practice_sentences_async.side_effect = None
        dictionary.side_effect = None
        dictionary.return_value = "A saved definition."
        self.assertEqual(self.client.post(f"/texts/{ident}/retry").status_code, 200)
        self.worker.process_one_job()
        after = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(after["original_paragraphs"], before)
        self.assertEqual(after["readiness"]["exercises"]["status"], "ready")
        self.assertEqual(after["readiness"]["dictionary"]["status"], "ready")
        self.assertEqual(len(self.requests), 1)

    def test_optional_stage_lease_loss_keeps_originals_without_completing_job(self):
        from repositories.job_repository import LeaseLostError
        self.enable_azure()
        self.llm.generate_practice_sentences_async.side_effect = LeaseLostError("Lease lost during exercises")
        ident = self.upload(CASES[0]["source"])
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(data["readiness"]["translations"], "ready")
        self.assertEqual(data["readiness"]["exercises"]["status"], "pending")
        self.assertEqual(data["status"], "processing")
        jobs = self.job_repo.load_jobs_by_text(ident, "owner_local_default")
        self.assertEqual(jobs[0].status, "leased")
        self.assertEqual(len(self.requests), 1)

    def test_idiom_does_not_save_literal_translation_or_retry_job(self):
        self.enable_azure()
        ident = self.upload(CASES[2]["source"])
        self.worker.process_one_job()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(data["status"], "failed")
        self.assertIn("needs translation review", data["error_message"])
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["translation"], "")
        jobs = self.job_repo.load_jobs_by_text(ident, "owner_local_default")
        self.assertEqual(jobs[0].status, "dead_letter")
        self.assertEqual(jobs[0].attempt_count, 1)
        self.assertFalse(self.worker.process_one_job())

    def test_character_usage_exports_and_account_erasure_keeps_only_anonymous_quota(self):
        from api.routes import user
        self.enable_azure()
        ident = self.upload(CASES[0]["source"])
        self.worker.process_one_job()
        with mock.patch.object(user, "engine", self.engine):
            exported = self.client.get("/user/export")
            self.assertEqual(exported.status_code, 200, exported.text)
            calls = exported.json()["provider_calls"]
            azure = next(c for c in calls if c["provider"] == "azure")
            self.assertEqual(azure["characters"], len(CASES[0]["source"]))
            erased = self.client.delete("/user/account")
            self.assertEqual(erased.status_code, 200, erased.text)
        with Session(self.engine) as session:
            call = session.exec(select(ProviderCallRecord).where(ProviderCallRecord.provider == "azure")).one()
            self.assertTrue(call.owner_id.startswith("erased:"))
            self.assertIsNone(call.request_hash)
            self.assertEqual(call.characters, len(CASES[0]["source"]))
            self.assertEqual(len(session.exec(select(LlmLogRecord)).all()), 0)
        self.assertEqual(self.client.get(f"/texts/{ident}").status_code, 404)

    def test_partial_hints_persist_and_can_be_edited_without_filling_every_gap(self):
        self.enable_azure()
        case = CASES[3]
        ident = self.upload(case["source"])
        self.worker.process_one_job()
        from repositories.text_repository import TextRepository
        repo = TextRepository(self.engine)
        row = repo.load_sentences(ident, "owner_local_default")[0]
        hints, _ = make_hints(GermanChunker().parse(case["source"]), case["translation"], case["projection"])
        row.translation_hints = [h.model_dump() for h in hints]
        row.alignment_metadata = {"mode": "partial", "derivation_version": "de-alignment-v3"}
        repo.update_sentence(row)
        # Retire the original pending annotation to exercise editing historical hints.
        with Session(self.engine) as session:
            from models.jobs import BackgroundJobRecord
            for job in session.exec(select(BackgroundJobRecord).where(BackgroundJobRecord.text_id == ident)).all():
                job.status = "completed"
                session.add(job)
            session.commit()
        data = self.client.get(f"/texts/{ident}").json()["data"]
        sentence = data["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(data["status"], "processed")
        self.assertEqual(sentence["hint_status"], "partial")
        self.assertEqual(len(sentence["translation_hints"]), 12)
        hints = sentence["translation_hints"]
        values = [None if h.get("available") is False else h["hint"] for h in hints]
        index = next(i for i, h in enumerate(hints) if h["words"] == ["gleich"])
        values[index] = "shortly"
        payload = {"target_type": "original", "sentence_index": 0, "source": case["source"],
                   "expected_translation": sentence["translation"], "expected_hints": [h["hint"] for h in hints],
                   "translation": sentence["translation"], "hints": values}
        response = self.client.patch(f"/texts/{ident}/annotations", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        updated = self.client.get(f"/texts/{ident}").json()["data"]["original_paragraphs"][0]["sentences"][0]
        equal = next(h for h in updated["translation_hints"] if h["words"] == ["gleich"])
        self.assertEqual(equal["hint"], "shortly")
        self.assertEqual(updated["alignment_metadata"]["mode"], "manual")
        self.assertIsNone(updated["alignment_metadata"]["target_coverage"])
        self.assertNotEqual(equal.get("available"), False)
        self.assertEqual(next(h for h in updated["translation_hints"] if h["words"] == ["das"])["available"], False)
        self.assertEqual(len(self.requests), 1)

    def test_existing_automatic_highlights_upgrade_semantically_without_retranslation(self):
        from repositories.text_repository import TextRepository
        from schemas.texts import HintGroup
        from services.hint_validation import source_tokens
        self.enable_azure()
        case = CASES[1]
        ident = self.upload(case["source"])
        self.worker.process_one_job()
        self.client.post(f"/texts/{ident}/progress", json={"sentence_index": 0})
        repo = TextRepository(self.engine)
        row = repo.load_sentences(ident, "owner_local_default")[0]
        old_hints, _ = make_hints(GermanChunker().parse(case["source"]), case["translation"], case["projection"])
        row.translation_hints = [h.model_dump() for h in old_hints]
        row.alignment_metadata = {"mode": "aligned", "derivation_version": "de-alignment-v3", "raw_projection": case["projection"]}
        repo.update_sentence(row)
        self.llm.generate_hints_async = mock.AsyncMock(return_value=[HintGroup(words=source_tokens(case["source"]), hint="New semantic gloss", kind="group")])
        before = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(self.client.post(f"/texts/{ident}/hints", json={"target_type": "original", "sentence_index": 0, "retry": True}).status_code, 200)
        # Promotion upgrades the pending job snapshot, with no duplicate request.
        self.worker.process_one_job()
        after = self.client.get(f"/texts/{ident}").json()["data"]
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(after["source_text"], before["source_text"])
        self.assertEqual(after["completed_sentence_indices"], [0])
        new = after["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(new["translation"], case["translation"])
        self.assertEqual(new["translation_hints"][0]["hint"], "New semantic gloss")
        self.assertEqual(new["alignment_metadata"]["raw_projection"], case["projection"])
        self.assertEqual(new["alignment_metadata"]["derivation_version"], "semantic-hints-v1")
        self.llm.generate_hints_async.assert_awaited_once_with(case["source"], case["translation"], "German", "owner_local_default")
