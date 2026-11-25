"""Active prototype: Ultra typed tools, one-pass annotations, bounded format repair."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from sqlmodel import SQLModel, Session, create_engine, select

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/backend"))
from core.settings import Settings  # noqa: E402
from models.llm_logs import LlmLogRecord  # noqa: E402
from models.providers import ProviderCallRecord
from repositories.job_repository import JobRepository
from repositories.text_repository import TextRepository
from schemas.texts import PracticeSentencesResponse
from services.preprocessing_service import PreprocessingService
from services.text_service import TextService  # noqa: E402
from schemas.quality import GENERATION_POLICY_VERSION  # noqa: E402
from services.llm_service import LlmService  # noqa: E402
from services.provider_governor import ProviderGovernor  # noqa: E402
import test_llm_provider_fallback as historical  # noqa: E402

MODEL = "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"


class SimpleGenerationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(os.environ, {"OPENROUTER_API_KEY": "fake"}, clear=True)
        )
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(
            f"sqlite:///{temp}/test.sqlite", connect_args={"check_same_thread": False}
        )
        SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.cfg = Settings(openrouter_rpm=100, daily_token_limit=1000000)
        self.requests = []

    def service(self, *, fail_first=False, bad_span_first=False, corrupt_first=False, corrupt_always=False):
        def handler(request):
            if request.method == "GET":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": MODEL.split(":", 1)[1],
                                "pricing": {"prompt": "0", "completion": "0"},
                                "supported_parameters": [
                                    "tools",
                                    "tool_choice",
                                    "reasoning",
                                ],
                            }
                        ]
                    },
                )
            self.requests.append(request)
            body = json.loads(request.content)
            self.assertEqual(body["model"], MODEL.split(":", 1)[1])
            self.assertEqual(body["reasoning"], {"enabled": False})
            self.assertEqual(
                body["provider"]["max_price"],
                {"prompt": 0, "completion": 0, "request": 0},
            )
            response = historical.LlmProviderFallbackTests.success(
                request, invalid=fail_first and len(self.requests) == 1
            )
            if corrupt_always or (corrupt_first and len(self.requests) == 1):
                data = response.json()
                call = data["choices"][0]["message"]["tool_calls"][0]["function"]
                output = json.loads(call["arguments"])
                if "translation" in output:
                    output["translation"] = "E"
                else:
                    for group in output["translation_hints"]:
                        group["hint"] = "m"
                call["arguments"] = json.dumps(output)
                return httpx.Response(200, json=data)
            if bad_span_first and len(self.requests) == 1:
                data = response.json()
                call = data["choices"][0]["message"]["tool_calls"][0]["function"]
                output = json.loads(call["arguments"])
                output["translation_hints"][0]["english_spans"][0]["source_indices"] = []
                call["arguments"] = json.dumps(output)
                return httpx.Response(200, json=data)
            return response

        service = LlmService(
            str(self.cfg.translation_prompt_file),
            "apps/backend/prompts/generate_practice.md",
            self.cfg.model_name,
            self.cfg.structured_model_name,
            self.cfg.fallback_models,
            governor=ProviderGovernor(self.engine, self.cfg),
            transport=httpx.MockTransport(handler),
        )
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        service._source_evidence = AsyncMock(
            side_effect=AssertionError("Source analysis is outside the normal flow")
        )
        service._review_output = AsyncMock(
            side_effect=AssertionError("Semantic critique is outside the normal flow")
        )
        return service

    def test_default_is_ultra_without_groq_or_paid_fallback(self):
        self.assertEqual(self.cfg.model_name, MODEL)
        self.assertEqual(self.cfg.structured_model_name, MODEL)
        self.assertEqual(self.cfg.fallback_models, [])
        with patch.dict(os.environ, {"MODEL_NAME": "groq:future-fast-model"}):
            self.assertEqual(Settings().structured_model_name, "groq:future-fast-model")

    def test_normal_multi_paragraph_enrichment_uses_only_single_sentence_requests(self):
        llm = self.service()
        self.assertFalse(llm.supports_sentence_batches)
        llm.translate_batch_async = AsyncMock(side_effect=AssertionError("Batching is parked"))
        llm.plan_translation_batches = Mock(side_effect=AssertionError("Batch planning is parked"))
        llm.generate_practice_sentences_async = AsyncMock(return_value=PracticeSentencesResponse(sentences=[]))
        dictionary = Mock()
        dictionary.translate_word.return_value = "Saved definition"
        service = TextService(TextRepository(self.engine), llm, PreprocessingService(), dictionary,
                              job_repository=JobRepository(self.engine), durable_workflow=False)
        source = "Der Hund läuft. Die Katze schläft.\n\nDas Kind lacht. Der Vogel singt."
        record = service.upload(source, "simple", language="German", title="Singleton test",
                                author="Synthetic", category="Test", difficulty_level="A1")
        assert record.id is not None
        service.process_pending_text(record.id, "simple")
        data = service.get_one(str(record.id), "simple")
        self.assertEqual(data.status, "processed")
        self.assertEqual(data.source_text, source)
        self.assertEqual(len(self.requests), 4)
        self.assertEqual([len(p.sentences) for p in data.original_paragraphs], [2, 2])
        self.assertTrue(all(s.translation for p in data.original_paragraphs for s in p.sentences))
        for request in self.requests:
            payload = json.loads(next(m["content"] for m in json.loads(request.content)["messages"] if m["role"] == "user"))
            self.assertIn("sentence", payload)
            self.assertNotIn("sentences", payload)
        llm.translate_batch_async.assert_not_called()
        llm.plan_translation_batches.assert_not_called()

    def test_translation_is_one_structurally_validated_accounted_request(self):
        result, usage = asyncio.run(
            self.service().translate_sentence_with_usage_async(
                "Test", "Der Hund läuft.", "Der Hund läuft.", owner_id="simple"
            )
        )
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(result.translation_hints), 3)
        self.assertEqual(getattr(result, "quality_policy"), GENERATION_POLICY_VERSION)
        self.assertEqual(usage.total_tokens, 120)
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual(
                [(c.provider, c.task) for c in calls], [("openrouter", "translation")]
            )
            self.assertEqual(len(session.exec(select(LlmLogRecord)).all()), 1)

    def test_missing_english_source_link_gets_bounded_accounted_repair(self):
        result = asyncio.run(self.service(bad_span_first=True).translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(result.translation_hints[0].hint, "[1:Test meaning]")
        first = json.loads(self.requests[0].content)
        defs = first["tools"][0]["function"]["parameters"]["$defs"]
        self.assertIn("SourceHint", defs)
        self.assertIn("SourceSpan", defs)
        self.assertNotIn("SimpleHint", defs)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 2)

    def test_invalid_coverage_still_gets_only_one_accounted_format_repair(self):
        result = asyncio.run(
            self.service(fail_first=True).translate_sentence_async(
                "Test", "", "Der Hund läuft."
            )
        )
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(len(result.translation_hints), 3)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 2)

    def test_five_exercises_use_six_calls_without_review_and_share_usage_context(self):
        result, usage = asyncio.run(
            self.service().generate_practice_sentences_with_usage_async(
                ["Hund"], owner_id="simple"
            )
        )
        self.assertEqual(len(self.requests), 6)
        self.assertEqual(len(result.sentences), 5)
        self.assertTrue(all(not sentence.translation_hints for sentence in result.sentences))
        self.assertEqual(usage.total_tokens, 720)
        self.assertEqual(getattr(result, "quality_policy"), GENERATION_POLICY_VERSION)
        with Session(self.engine) as session:
            logs = session.exec(select(LlmLogRecord)).all()
            self.assertEqual(
                [entry.task for entry in logs], ["practice"] + ["translation_plain"] * 5
            )
            self.assertEqual(len({entry.run_id for entry in logs}), 1)

    def test_metadata_is_single_pass_too(self):
        self.service().extract_metadata("Der Hund läuft.")
        self.assertEqual(len(self.requests), 1)

    def test_simple_hint_groups_need_no_labels_or_justifications(self):
        from schemas.quality import simple_annotation_schema
        from services.hint_validation import bind_simple_translation

        schema = simple_annotation_schema(["Die", "Katze", "ruft", "an"])
        self.assertNotIn("reason", str(schema.model_json_schema()))
        self.assertNotIn("kind", str(schema.model_json_schema()))
        draft = schema.model_validate(
            {
                "translation": "The cat calls.",
                "translation_hints": [
                    {"word_indices": [0, 1], "hint": "the cat"},
                    {"word_indices": [2, 3], "hint": "calls"},
                ],
            }
        )
        bound = bind_simple_translation("Die Katze ruft an.", draft)
        self.assertEqual(bound.translation_hints[0].words, ["Die", "Katze"])
        self.assertEqual(bound.translation_hints[1].hint, "calls")

    def test_simple_contract_rejects_missing_duplicate_and_reordered_occurrences(self):
        from pydantic import ValidationError
        from schemas.quality import simple_annotation_schema
        from services.hint_validation import bind_simple_translation

        schema = simple_annotation_schema(["Sie", "ruft", "ihn", "an"])
        for indices in ([0, 1, 2], [0, 1, 2, 2], [0, 3, 2, 1], [0, 1, 2, 9]):
            with (
                self.subTest(indices=indices),
                self.assertRaises((ValueError, ValidationError)),
            ):
                bind_simple_translation(
                    "Sie ruft ihn an.",
                    schema.model_validate(
                        {
                            "translation": "She calls him.",
                            "translation_hints": [
                                {"word_indices": indices, "hint": "she calls him"}
                            ],
                        }
                    ),
                )
        bound = bind_simple_translation(
            "Sie ruft ihn an.",
            schema.model_validate(
                {
                    "translation": "She calls him.",
                    "translation_hints": [
                        {"word_indices": [0], "hint": "she"},
                        {"word_indices": [1, 3], "hint": "calls"},
                        {"word_indices": [2], "hint": "him"},
                    ],
                }
            ),
        )
        self.assertEqual(bound.translation_hints[1].words, ["ruft", "an"])

    def test_durable_worker_uses_real_sdk_and_associates_every_provider_receipt(self):
        from worker import Worker
        from repositories.cache_repository import CacheRepository
        llm = self.service()
        dictionary = Mock()
        dictionary.translate_word.return_value = "Saved definition"
        jobs = JobRepository(self.engine)
        service = TextService(TextRepository(self.engine), llm, PreprocessingService(), dictionary,
            job_repository=jobs, cache_repository=CacheRepository(self.engine), daily_token_limit=1000000)
        record = service.upload("Der kleine Hund wartet vor dem Haus.", "simple", language="German", title="SDK recovery",
            author="Fixture", category="Test", difficulty_level="A1")
        assert record.id is not None
        worker = Worker(jobs, service)
        for _ in range(100):
            if not worker.process_one_job():
                break
        data = service.get_one(str(record.id), "simple")
        self.assertEqual(data.readiness.translations, "ready")
        self.assertEqual(len(data.practice_sentences), 5)
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertTrue(calls)
            self.assertTrue(all(c.background_job_id is not None and c.background_work_key for c in calls))
            self.assertTrue(all(c.status == "succeeded" for c in calls))
        self.assertTrue(all(j.status == "completed" for j in jobs.load_jobs_by_text(record.id, "simple")))

    def test_durable_transport_timeout_stops_after_one_dispatched_request(self):
        from worker import Worker
        llm = self.service()
        assert llm._client is not None
        from typing import cast
        from services.llm_service import _GovernedTransport
        adapter = cast(_GovernedTransport, llm._client._transport)
        original = adapter.transport
        dispatched = []
        async def timeout(request):
            if request.method == "GET":
                return await original.handle_async_request(request)
            dispatched.append(request)
            raise httpx.ReadTimeout("Synthetic uncertain response")
        adapter.transport = httpx.MockTransport(timeout)
        dictionary = Mock()
        dictionary.translate_word.return_value = "Saved definition"
        jobs = JobRepository(self.engine)
        service = TextService(TextRepository(self.engine), llm, PreprocessingService(), dictionary,
            job_repository=jobs, daily_token_limit=1000000)
        record = service.upload("Der Hund läuft.", "simple", language="German", title="Timeout fixture",
            author="Fixture", category="Test", difficulty_level="A1")
        assert record.id is not None
        worker = Worker(jobs, service)
        worker.process_one_job()
        worker.process_one_job()
        self.assertEqual(len(dispatched), 1)
        job = next(j for j in jobs.load_jobs_by_text(record.id, "simple") if j.task_type == "translate_original")
        self.assertEqual(job.status, "unknown_outcome")
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual(len(calls), 1)
            self.assertEqual((calls[0].status, calls[0].background_work_key), ("unknown", job.work_identity))
