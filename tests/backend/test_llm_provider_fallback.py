"""Exercise real SDK serialization against fake HTTP, without provider credentials."""

import asyncio
import json
import os
import re
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

import httpx
import sqlmodel
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.usage import RunUsage
from sqlmodel import Session, col, select

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

from core.settings import Settings
from models.cache import TokenUsageRecord
from models.llm_logs import LlmLogRecord
from models.texts import TextRecord
from core.llm_context import llm_text_id
from services.preprocessing_service import PreprocessingService
from services.text_service import TextService
from repositories.text_repository import TextRepository
from models.providers import ProviderCallRecord
from schemas.texts import SentenceTranslation
from services.llm_service import LlmNotConfiguredError, LlmService, _can_create_model, should_fallback
from services.provider_governor import ProviderGovernor


class LlmProviderFallbackTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "fake", "DEEPSEEK_API_KEY": "fake"}, clear=True))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = sqlmodel.create_engine(f"sqlite:///{directory}/llm.sqlite", connect_args={"check_same_thread": False})
        sqlmodel.SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.cfg = Settings(groq_max_wait_seconds=0, daily_token_limit=1_000_000, groq_tpm=100_000)
        self.governor = ProviderGovernor(self.engine, self.cfg)
        self.requests = []

    def service(self, handler, *, isolate_source_analysis=True):
        service = LlmService("apps/backend/prompts/translate_sentence.md", "apps/backend/prompts/generate_practice.md",
                             "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-120b", ["deepseek:deepseek-flash"],
                             governor=self.governor, transport=httpx.MockTransport(handler))
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        # These historical fixtures exercise the retained experimental semantic path.
        # Normal single-pass behavior is covered in test_simple_generation.py.
        async def historical_generate(task, prompt, output_type, owner_id, source_text=None):
            if task == "translation_plain":
                task, output_type = "translation", SentenceTranslation
                payload = json.loads(prompt)
                payload["source_tokens"] = {str(i): word for i, word in enumerate((source_text or "").rstrip(".!?").split())}
                prompt = json.dumps(payload)
            return await service._execute_checked(task, prompt, output_type, owner_id, source_text)
        service._generate_once = historical_generate
        service.translate_text_async = service.translate_sentence_async
        if isolate_source_analysis:
            self.stub_source_analysis(service)
        return service

    @staticmethod
    def stub_source_analysis(service):
        # Source evidence has dedicated real-SDK coverage below. Legacy provider,
        # repair and routing scenarios isolate that stage from their call counts.
        from pydantic_ai.usage import RunUsage
        from schemas.quality import SourceEvidence
        service._source_evidence = mock.AsyncMock(return_value=(SourceEvidence(
            source_meaning="Synthetic test evidence", words=[], relations=[], unresolved_references=[]),
            RunUsage(), "groq:openai/gpt-oss-120b"))

    @staticmethod
    def exercise_output():
        examples = [("Der Hund läuft.", "The dog runs."), ("Die Katze schläft.", "The cat sleeps."),
                    ("Das Kind lacht.", "The child laughs."), ("Der Vogel singt.", "The bird sings."),
                    ("Die Sonne scheint.", "The sun shines.")]
        return {"sentences": [{"sentence": source, "translation": translation,
                "translation_hints": [{"words": [word.strip(".!?")], "hint": "Synthetic contextual meaning"}
                                      for word in source.split()]} for source, translation in examples]}

    @staticmethod
    def success(request, invalid=False):
        body = json.loads(request.content)
        schema = body.get("response_format", {}).get("json_schema", {}).get("schema")
        tool = (body.get("tools") or [{}])[0].get("function", {})
        words = []
        properties = (schema or tool.get("parameters", {})).get("properties", {})
        if not properties:
            key = next((key for key in ("approved", "difficulty_level", "sentences", "translation_hints")
                        if f'\"{key}\"' in str(body["messages"])), "words")
            properties = {"title" if key == "difficulty_level" else key: {}}
            for name in ("source_meaning", "item_assessments"):
                if f'"{name}"' in str(body["messages"]):
                    properties[name] = {}
        if "approved" in properties:
            output = {"approved": True, "issues": [], "uncertainties": []}
            if "source_meaning" in properties:
                output.update(source_meaning="Synthetic contextual meaning", translation_supported=True,
                              english_hints_supported=True, chunk_checks=[], relation_checks=[])
                candidate = {}
                for message in body["messages"]:
                    if message.get("role") != "user":
                        continue
                    try:
                        payload = json.loads(message.get("content", ""))
                    except (ValueError, TypeError):
                        continue
                    if isinstance(payload, dict) and "candidate" in payload:
                        candidate = payload["candidate"]
                        break
                output["hint_checks"] = [{"hint_index": h["hint_index"], "english_meaning": h["hint"],
                    "language": "english", "meaning_supported": True} for h in candidate.get("hints", [])]
            if "item_assessments" in properties:
                output["item_assessments"] = [{"item_index": i, "literal_meaning": sentence["translation"],
                    "plausible": True, "level_fit": True, "meaningful_variation": True}
                    for i, sentence in enumerate(LlmProviderFallbackTests.exercise_output()["sentences"])]
        elif "title" in properties:
            output = {"title": "Garden", "difficulty_level": "A1", "language": "German", "author": None, "category": None}
        elif "relations" in properties:
            prompt = next(m["content"] for m in body["messages"] if m.get("role") == "user")
            words = list(json.loads(prompt)["source_tokens"].values())
            output = {"source_meaning": "Independent source meaning", "words": {
                str(i): {"lemma": word, "role": "synthetic source role", "meaning": "source contribution"}
                for i, word in enumerate(words)}, "relations": [], "unresolved_references": []}
        elif "words" in properties:
            output = {"words": [{"word": "Hund", "count": 2}]}
        elif "sentences" in properties:
            output = LlmProviderFallbackTests.exercise_output()
        else:
            source = "Der Hund läuft."
            for message in body["messages"]:
                if message.get("role") == "user":
                    try:
                        source = json.loads(message.get("content", "")).get("sentence", source)
                    except (ValueError, TypeError):
                        pass
            words = [re.sub(r"[.,!?]+$", "", w) for w in source.split()]
            output = {"translation": 42 if invalid else "The dog runs.", "translation_hints": [{"word_indices": [index], "hint": "Test meaning", "kind": "word", "reason": None} for index, word in enumerate(words)]}
        if "SourceHint" in (schema or tool.get("parameters", {})).get("$defs", {}):
            output["translation_hints"] = [{"word_indices": hint["word_indices"], "english_spans": [
                {"source_indices": hint["word_indices"], "text": hint["hint"]}]} for hint in output["translation_hints"]]
        if "SimpleHint" in (schema or tool.get("parameters", {})).get("$defs", {}):
            output["translation_hints"] = [{"word_indices": hint["word_indices"], "hint": hint["hint"]} for hint in output["translation_hints"]]
        if (schema or tool.get("parameters", {})).get("properties") and set(properties) == {"translation"}:
            output = {"translation": 42 if invalid else "The dog runs."}
        if (schema or tool.get("parameters", {})).get("properties") and set(properties) == {"translation_hints"}:
            output = {"translation_hints": [{"word_indices": [i], "hint": "meaning"} for i in range(len(words))]}
        if "LinkedGroupHint" in (schema or tool.get("parameters", {})).get("$defs", {}):
            linked_groups = output.get("translation_hints")
            if isinstance(linked_groups, list):
                for hint in linked_groups:
                    hint.update(mode="links", english_spans=[{"text": hint["hint"], "word_indices": hint["word_indices"]}])
        output = LlmProviderFallbackTests.audit_maps(output)
        message = {"role": "assistant", "content": json.dumps(output)}
        if tool:
            message = {"role": "assistant", "content": None, "tool_calls": [{"id": "call_test", "type": "function", "function": {"name": tool["name"], "arguments": json.dumps(output)}}]}
        model = "deepseek-flash-actual" if request.url.host == "api.deepseek.com" else body["model"]
        return httpx.Response(200, json={"id": "test", "object": "chat.completion", "created": 1, "model": model,
                                       "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if tool else "stop"}],
                                       "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}})

    def test_transient_failover_records_actual_provider_and_shared_cooldown(self):
        def handler(request):
            self.requests.append(request)
            if request.url.host == "api.groq.com":
                return httpx.Response(429, headers={"retry-after": "60"}, json={"error": {"message": "quota"}})
            self.assertEqual(json.loads(request.content)["thinking"], {"type": "disabled"})
            return self.success(request)
        service = self.service(handler)
        for _ in range(2):
            result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft.", owner_id="reader"))
            self.assertEqual(getattr(result, "provider"), "deepseek")
        self.assertEqual([request.url.host for request in self.requests], ["api.groq.com"] + ["api.deepseek.com"] * 4)
        with Session(self.engine) as session:
            usage = session.exec(select(TokenUsageRecord)).all()
            self.assertEqual(len(usage), 4)
            self.assertTrue(all(row.provider == "deepseek" and row.model == "deepseek-flash-actual" and row.owner_id == "reader" for row in usage))
            self.assertTrue(all(row.estimated_cost_usd > 0 for row in usage))

    def test_permanent_errors_do_not_call_paid_fallback_or_retry(self):
        for status in (400, 401, 403, 404, 422):
            with self.subTest(status=status):
                self.requests.clear()
                def handler(request):
                    self.requests.append(request)
                    return httpx.Response(status, json={"error": {"message": "invalid configuration"}})
                service = self.service(handler)
                with self.assertRaises(ModelHTTPError) as error:
                    service.extract_metadata("Der Hund läuft.")
                self.assertEqual(error.exception.status_code, status)
                self.assertEqual(len(self.requests), 1)
                self.assertEqual(self.requests[0].url.host, "api.groq.com")

    def test_local_daily_budget_reason_survives_real_sdk_without_paid_fallback(self):
        from services.enrichment_errors import enrichment_failure_message
        self.cfg.daily_token_limit = 1000
        service = self.service(lambda request: self.requests.append(request) or self.success(request))
        with self.assertRaises(ModelHTTPError) as failed:
            asyncio.run(service.generate_practice_sentences_async(["Hund"], owner_id="reader"))
        message = enrichment_failure_message(failed.exception)
        assert message is not None
        self.assertIn("remaining daily AI token allowance", message)
        self.assertIn("1,000 tokens", message)
        self.assertIn("request reserves up to", message)
        self.assertIn("00:00 UTC", message)
        self.assertEqual(self.requests, [])
        self.assertFalse(should_fallback(failed.exception))

    def test_all_task_types_are_accounted_and_groq_uses_strict_schema(self):
        def handler(request):
            self.requests.append(request)
            body = json.loads(request.content)
            self.assertTrue(body["response_format"]["json_schema"]["strict"])
            self.assertEqual(body["reasoning_effort"], "low")
            output_limit = body.get("max_completion_tokens", body.get("max_tokens"))
            self.assertEqual(output_limit, min(self.cfg.llm_practice_max_output_tokens, self.cfg.llm_max_output_tokens) if "sentences" in body["response_format"]["json_schema"]["schema"]["properties"] else self.cfg.llm_max_output_tokens)
            return self.success(request)
        service = self.service(handler, isolate_source_analysis=False)
        service.extract_metadata("Der Hund läuft.", owner_id="reader")
        service.filter_meaningful_words([{"word": "Hund", "count": 2}], "German", owner_id="reader")
        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft.", owner_id="reader"))
        asyncio.run(service.generate_practice_sentences_async(["Hund"], owner_id="reader"))
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual({row.task for row in calls}, {"metadata", "metadata_review", "filter", "translation", "translation_source", "translation_review", "practice", "practice_review"})
            self.assertEqual(len(session.exec(select(TokenUsageRecord)).all()), 23)
            self.assertTrue(all(row.owner_id == "reader" and row.status == "succeeded" for row in calls))

    def test_qwen_native_schema_profile_and_reasoning_setting(self):
        self.cfg.model_name = self.cfg.structured_model_name = "groq:qwen/qwen3.8-27b"
        def handler(request):
            body = json.loads(request.content)
            self.assertTrue(body["response_format"]["json_schema"]["strict"])
            self.assertEqual(body["reasoning_effort"], "none")
            schema = body["response_format"]["json_schema"]["schema"]
            self.assertIs(schema["additionalProperties"], False)
            self.assertTrue(all(value.get("additionalProperties") is False for value in schema.get("$defs", {}).values() if value.get("type") == "object"))
            return self.success(request)
        service = LlmService("apps/backend/prompts/translate_sentence.md", "apps/backend/prompts/generate_practice.md",
                             self.cfg.model_name, self.cfg.structured_model_name, [], governor=self.governor,
                             transport=httpx.MockTransport(handler))
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        asyncio.run(service.translate_sentence_async("Test", "", "Bonjour.", source_language="French"))

    def test_validation_repair_is_bounded_and_each_response_accounted(self):
        def handler(request):
            self.requests.append(request)
            return self.success(request, invalid=len(self.requests) == 1)
        service = self.service(handler)
        result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(result.translation, "The dog runs.")
        self.assertEqual(len(self.requests), 3)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(TokenUsageRecord)).all()), 3)

    def test_exhausted_fallback_budget_blocks_network_request(self):
        self.cfg.deepseek_daily_usd = 0
        def handler(request):
            self.requests.append(request)
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        service = self.service(handler)
        with self.assertRaises(ModelHTTPError) as error:
            asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(error.exception.status_code, 402)
        self.assertEqual(len(self.requests), 1)

    def test_timeout_falls_back_once(self):
        def handler(request):
            self.requests.append(request)
            if request.url.host == "api.groq.com":
                raise httpx.ReadTimeout("timeout", request=request)
            return self.success(request)
        service = self.service(handler)
        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 4)

    def test_offline_and_configuration_checks(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(_can_create_model("groq:openai/gpt-oss-120b"))
            service = self.service(lambda request: self.fail("offline service sent HTTP"))
            self.assertFalse(service.is_configured)
            with self.assertRaises(LlmNotConfiguredError):
                service.extract_metadata("Test")
        with self.assertRaises(ValueError):
            _can_create_model("typo:some-model")
        self.assertFalse(should_fallback(ValueError("bad schema")))

    def openrouter_service(self, handler, model="nvidia/nemotron-3-super-120b-a12b:free", pricing=None):
        os.environ["OPENROUTER_API_KEY"] = "fake"
        def wrapped(request):
            if request.method == "GET":
                self.assertEqual(str(request.url), "https://openrouter.ai/api/v1/models")
                self.assertNotIn("authorization", request.headers)
                return httpx.Response(200, json={"data": [{"id": model,
                    "pricing": pricing if pricing is not None else {"prompt": "0", "completion": "0"},
                    "reasoning": {"mandatory": model.startswith("minimax/"), "supported_efforts": ["high", "low"]},
                    "supported_parameters": ["structured_outputs", "response_format", "tools", "tool_choice", "reasoning"]}]})
            self.requests.append(request)
            return handler(request)
        service = LlmService("apps/backend/prompts/translate_sentence.md", "apps/backend/prompts/generate_practice.md",
                             f"openrouter:{model}", f"openrouter:{model}", [], governor=self.governor,
                             transport=httpx.MockTransport(wrapped))
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        async def historical_generate(task, prompt, output_type, owner_id, source_text=None):
            if task == "translation_plain":
                task, output_type = "translation", SentenceTranslation
                payload = json.loads(prompt)
                payload["source_tokens"] = {str(i): word for i, word in enumerate((source_text or "").rstrip(".!?").split())}
                prompt = json.dumps(payload)
            return await service._execute_checked(task, prompt, output_type, owner_id, source_text)
        service._generate_once = historical_generate
        service.translate_text_async = service.translate_sentence_async
        self.stub_source_analysis(service)
        return service

    def test_openrouter_free_serialization_all_tasks_and_actual_model(self):
        self.cfg.openrouter_rpm = 100  # Serialization coverage, not a rate-limit test.
        def handler(request):
            body = json.loads(request.content)
            self.assertEqual(request.url.host, "openrouter.ai")
            self.assertEqual(body["provider"], {"allow_fallbacks": False, "require_parameters": True,
                                              "max_price": {"prompt": 0, "completion": 0, "request": 0}})
            self.assertNotIn("models", body)
            self.assertEqual(body["reasoning"], {"enabled": False})
            self.assertTrue(body["response_format"]["json_schema"]["strict"])
            response = self.success(request)
            data = response.json()
            data["model"] = "actual-model-version"
            data["usage"]["cost"] = 0
            return httpx.Response(200, json=data)
        self.cfg.deepseek_daily_usd = self.cfg.deepseek_monthly_usd = 0
        service = self.openrouter_service(handler)
        service.extract_metadata("Der Hund läuft.")
        service.filter_meaningful_words([{"word": "Hund", "count": 2}], "German")
        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        asyncio.run(service.generate_practice_sentences_async(["Hund"]))
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual(len(calls), 17)
            self.assertTrue(all(c.provider == "openrouter" and c.cost_microusd == 0 and c.response_model == "actual-model-version" for c in calls))

    def test_openrouter_ultra_uses_typed_tool_output(self):
        def handler(request):
            body = json.loads(request.content)
            self.assertIn("tools", body)
            self.assertNotIn("response_format", body)
            return self.success(request)
        service = self.openrouter_service(handler, "nvidia/nemotron-3-ultra-550b-a55b:free")
        service.extract_metadata("Test")

    def test_openrouter_catalog_price_blocks_before_inference(self):
        for pricing in ({"prompt": "0.001", "completion": "0"}, {"prompt": "0"},
                        {"prompt": "0", "completion": "0", "request": "1"}):
            service = self.openrouter_service(lambda request: self.fail("Paid inference attempted"), pricing=pricing)
            with self.assertRaises(ModelHTTPError) as error:
                service.extract_metadata("Test")
            self.assertEqual(error.exception.status_code, 400)
        with self.assertRaises(ValueError):
            _can_create_model("openrouter:nvidia/paid-model")
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 0)

    def test_openrouter_permanent_errors_no_retry_or_fallback(self):
        for code in (400, 401, 402, 403, 404, 422):
            self.requests.clear()
            service = self.openrouter_service(lambda request: httpx.Response(code, json={"error": {"message": "blocked"}}))
            with self.assertRaises(ModelHTTPError):
                service.extract_metadata("Test")
            self.assertEqual(len(self.requests), 1)

    def test_openrouter_repair_attempt_is_reserved_separately(self):
        service = self.openrouter_service(lambda request: self.success(request, invalid=len(self.requests) == 1))
        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 3)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 3)

    def test_openrouter_429_blocks_following_dispatch(self):
        self.cfg.openrouter_max_wait_seconds = 0
        service = self.openrouter_service(lambda request: httpx.Response(429, headers={"retry-after": "60"}, json={"error": {"message": "quota"}}))
        for _ in range(2):
            with self.assertRaises(ModelHTTPError):
                service.extract_metadata("Test")
        self.assertEqual(len(self.requests), 1)

    def test_minimax_mandatory_reasoning_uses_low_effort_json_for_all_tasks(self):
        self.cfg.openrouter_rpm = 100  # Serialization coverage, not a rate-limit test.
        def handler(request):
            body = json.loads(request.content)
            self.assertEqual(body["reasoning"], {"effort": "low"})
            self.assertNotIn("tools", body)
            self.assertNotIn("tool_choice", body)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertFalse(body["provider"]["allow_fallbacks"])
            response = self.success(request).json()
            response["choices"][0]["message"] = self.success(request).json()["choices"][0]["message"]
            return httpx.Response(200, json=response)
        service = self.openrouter_service(handler, "minimax/minimax-m3.1-flash:free")
        service.extract_metadata("Test")
        service.filter_meaningful_words([{"word": "Hund", "count": 2}], "German")
        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        asyncio.run(service.generate_practice_sentences_async(["Hund"]))
        self.assertEqual(len(self.requests), 17)

    @staticmethod
    def missing_hints(request):
        data = LlmProviderFallbackTests.success(request).json()
        message = data["choices"][0]["message"]
        if message.get("tool_calls"):
            function = message["tool_calls"][0]["function"]
            output = json.loads(function["arguments"])
            output["translation_hints"] = []
            function["arguments"] = json.dumps(output)
        else:
            output = json.loads(message["content"])
            output["translation_hints"] = []
            message["content"] = json.dumps(output)
        return httpx.Response(200, json=data)

    def test_hint_coverage_repair_is_bounded_and_accounted(self):
        def handler(request):
            self.requests.append(request)
            return self.missing_hints(request) if len(self.requests) == 1 else self.success(request)
        service = self.service(handler)
        result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual([h.words for h in result.translation_hints], [["Der"], ["Hund"], ["läuft"]])
        self.assertEqual(len(self.requests), 3)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 3)

    def test_clause_hint_triggers_accounted_repair(self):
        def handler(request):
            self.requests.append(request)
            response = self.success(request)
            if len(self.requests) != 1:
                return response
            data = response.json()
            message = data["choices"][0]["message"]
            function = message.get("tool_calls", [{}])[0].get("function")
            output = json.loads(function["arguments"] if function else message["content"])
            output["translation_hints"] = [{"word_indices": [0, 1, 2], "hint": "The dog runs", "kind": "word", "reason": None}]
            if function:
                function["arguments"] = json.dumps(output)
            else:
                message["content"] = json.dumps(output)
            return httpx.Response(200, json=data)
        service = self.service(handler)
        result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual([h.words for h in result.translation_hints], [["Der"], ["Hund"], ["läuft"]])
        self.assertEqual(len(self.requests), 3)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 3)

    def chain(self, openrouter_handler):
        os.environ["OPENROUTER_API_KEY"] = "fake"
        def handler(request):
            if request.method == "GET":
                return httpx.Response(200, json={"data": [{"id": "minimax/minimax-m3.1-flash:free",
                    "pricing": {"prompt": "0", "completion": "0"},
                    "reasoning": {"mandatory": True, "supported_efforts": ["low"]},
                    "supported_parameters": ["response_format", "reasoning"]}]})
            self.requests.append(request)
            if request.url.host == "api.groq.com":
                return httpx.Response(503, json={"error": {"message": "unavailable"}})
            if request.url.host == "openrouter.ai":
                return openrouter_handler(request)
            return self.success(request)
        service = LlmService("apps/backend/prompts/translate_sentence.md", "apps/backend/prompts/generate_practice.md",
                             "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-120b",
                             ["openrouter:minimax/minimax-m3.1-flash:free", "deepseek:deepseek-flash"],
                             governor=self.governor, transport=httpx.MockTransport(handler))
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        async def historical_generate(task, prompt, output_type, owner_id, source_text=None):
            if task == "translation_plain":
                task, output_type = "translation", SentenceTranslation
                payload = json.loads(prompt)
                payload["source_tokens"] = {str(i): word for i, word in enumerate((source_text or "").rstrip(".!?").split())}
                prompt = json.dumps(payload)
            return await service._execute_checked(task, prompt, output_type, owner_id, source_text)
        service._generate_once = historical_generate
        service.translate_text_async = service.translate_sentence_async
        self.stub_source_analysis(service)
        return service

    def test_three_provider_chain_handles_schema_exhaustion_and_paid_caps(self):
        for paid_budget in (0, .5):
            with self.subTest(paid_budget=paid_budget):
                self.requests.clear()
                self.cfg.deepseek_daily_usd = paid_budget
                service = self.chain(self.missing_hints)
                if paid_budget:
                    result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
                    self.assertEqual(getattr(result, "provider"), "deepseek")
                else:
                    with self.assertRaises(ModelHTTPError) as error:
                        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
                    self.assertEqual(error.exception.status_code, 402)
                hosts = [r.url.host for r in self.requests]
                self.assertEqual(hosts.count("openrouter.ai"), 2 + int(bool(paid_budget)))
                self.assertEqual(hosts.count("api.deepseek.com"), int(bool(paid_budget)))

    def test_three_provider_chain_falls_back_on_openrouter_quota(self):
        service = self.chain(lambda request: httpx.Response(429, headers={"retry-after": "60"}, json={"error": {"message": "quota"}}))
        result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(getattr(result, "provider"), "deepseek")
        self.assertEqual([r.url.host for r in self.requests], ["api.groq.com", "openrouter.ai", "api.deepseek.com", "api.deepseek.com"])

    def test_three_provider_chain_does_not_spend_after_bad_credentials(self):
        service = self.chain(lambda request: httpx.Response(401, json={"error": {"message": "bad key"}}))
        with self.assertRaises(ModelHTTPError) as error:
            asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(error.exception.status_code, 401)
        self.assertNotIn("api.deepseek.com", [r.url.host for r in self.requests])

    def test_three_provider_chain_stops_at_valid_free_response(self):
        service = self.chain(self.success)
        result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(getattr(result, "provider"), "openrouter")
        self.assertEqual([r.url.host for r in self.requests], ["api.groq.com", "openrouter.ai", "openrouter.ai"])
        with Session(self.engine) as session:
            usage = session.exec(select(TokenUsageRecord)).all()
            self.assertEqual(len(usage), 2)
            self.assertEqual(usage[0].provider, "openrouter")
            self.assertEqual(usage[0].estimated_cost_usd, 0)


    def test_request_logs_capture_fallback_bodies_usage_and_source_context(self):
        def handler(request):
            if request.url.host == "api.groq.com":
                return httpx.Response(429, json={"error": {"message": "synthetic quota"}})
            return self.success(request)
        repo = TextRepository(self.engine)
        record = repo.save_text(TextRecord(owner_id="reader", title="Synthetic Garden", language="German"))
        service = self.service(handler)
        token = llm_text_id.set(record.id)
        try:
            asyncio.run(service.translate_sentence_async("Synthetic Garden", "", "Der Hund läuft.", owner_id="reader"))
        finally:
            llm_text_id.reset(token)
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord).order_by(col(LlmLogRecord.created_at))).all()
            self.assertEqual(len(rows), 4)
            self.assertEqual([row.status for row in rows], ["failed", "succeeded", "blocked", "succeeded"])
            self.assertEqual(len({row.run_id for row in rows}), 1)
            self.assertTrue(all(row.text_id == record.id and row.text_title == "Synthetic Garden" for row in rows))
            self.assertTrue(all("source_tokens" in row.request_body for row in rows))
            self.assertTrue(all("authorization" not in row.request_body.lower() for row in rows))
            self.assertEqual(rows[1].total_tokens, 120)
            self.assertEqual(rows[1].prompt_tokens, 100)
            self.assertEqual(rows[1].completion_tokens, 20)
            self.assertEqual(rows[1].response_model, "deepseek-flash-actual")
            self.assertIn("The dog runs.", rows[1].response_body or "")
            self.assertIsNone(rows[0].total_tokens)
            self.assertIsNotNone(rows[1].duration_ms)
            self.assertGreater(rows[1].estimated_cost_usd or 0, 0)

    def test_request_logs_capture_local_blocks_and_connection_failures(self):
        service = self.service(lambda request: self.success(request))
        self.cfg.daily_token_limit = 1
        with self.assertRaises(ModelHTTPError):
            service.extract_metadata("Synthetic source")
        with Session(self.engine) as session:
            blocked = session.exec(select(LlmLogRecord)).one()
            self.assertEqual(blocked.status, "blocked")
            self.assertIsNone(blocked.total_tokens)
            self.assertIsNone(blocked.provider_call_id)
        self.cfg.daily_token_limit = 1000000
        def broken(request):
            raise httpx.ConnectError("do not copy private exception content", request=request)
        service = self.service(broken)
        with self.assertRaises(Exception):
            service.extract_metadata("Synthetic source")
        with Session(self.engine) as session:
            failed = session.exec(select(LlmLogRecord).where(LlmLogRecord.status == "unknown")).all()
            self.assertEqual(len(failed), 2)
            self.assertTrue(all(row.error_type == "ConnectError" for row in failed))
            self.assertTrue(all(row.response_body is None and row.total_tokens is None for row in failed))

    def test_enrichment_pipeline_associates_all_request_tasks_with_text(self):
        repo = TextRepository(self.engine)
        record = repo.save_text(TextRecord(owner_id="reader", title="Synthetic", language="German", status="processing",
            source_text="Der Hund rennt.", intake_options={"filtering_method": "llm"}))
        assert record.id is not None
        dictionary = mock.Mock()
        dictionary.translate_word.return_value = "dog"
        service = TextService(repo, self.service(self.success, isolate_source_analysis=False), PreprocessingService(), dictionary)
        service.process_pending_text(record.id, "reader")
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord)).all()
            self.assertEqual({row.task for row in rows}, {"metadata", "metadata_review", "translation", "translation_source", "translation_review", "practice", "practice_review"})
            self.assertTrue(all(row.text_id == record.id and row.owner_id == "reader" for row in rows))
            self.assertTrue(all(row.status == "succeeded" for row in rows))
        self.assertIsNone(llm_text_id.get())


    def test_parallel_request_context_does_not_mix_owners_or_texts(self):
        # This test isolates context propagation; larger structured hint schemas
        # must not turn it into a TPM-capacity/fallback test.
        self.cfg.groq_tpm = 100_000
        repo = TextRepository(self.engine)
        sources = [repo.save_text(TextRecord(owner_id=owner, title=owner, language="German")) for owner in ("reader-a", "reader-b")]
        service = self.service(self.success)
        async def translate(source):
            token = llm_text_id.set(source.id)
            try:
                return await service.translate_sentence_async(source.title, "", "Der Hund läuft.", owner_id=source.owner_id)
            finally:
                llm_text_id.reset(token)
        async def run():
            return await asyncio.gather(*(translate(source) for source in sources))
        asyncio.run(run())
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord)).all()
            self.assertEqual(len(rows), 4)
            self.assertEqual({row.owner_id: row.text_id for row in rows}, {source.owner_id: source.id for source in sources})
            self.assertTrue(all(row.text_title == row.owner_id for row in rows))
            self.assertEqual(len({row.run_id for row in rows}), 2)

    @staticmethod
    def audit_maps(output):
        output = dict(output)
        for field, id_key in (("hint_checks", "hint_index"), ("chunk_checks", "hint_index"), ("relation_checks", "relation_index")):
            if isinstance(output.get(field), list) and output[field]:
                output[field] = {str(entry[id_key]): {k: v for k, v in entry.items() if k not in {id_key, "hint_indices"}}
                                 for entry in output[field]}
        return output

    @staticmethod
    def reviewed_response(request, output):
        data = LlmProviderFallbackTests.success(request).json()
        message = data["choices"][0]["message"]
        if "approved" in output:
            default = json.loads(message["tool_calls"][0]["function"]["arguments"] if message.get("tool_calls") else message["content"])
            output = {**default, **output}
        output = LlmProviderFallbackTests.audit_maps(output)
        if message.get("tool_calls"):
            message["tool_calls"][0]["function"]["arguments"] = json.dumps(output)
        else:
            message["content"] = json.dumps(output)
        return httpx.Response(200, json=data)

    def test_semantic_revision_is_bounded_and_all_calls_share_accounting_context(self):
        from schemas.quality import QUALITY_POLICY_VERSION
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 2:
                return self.reviewed_response(request, {"approved": False, "issues": [{
                    "item_index": 0, "dimension": "meaning", "explanation": "The candidate changes grammatical person."}], "uncertainties": []})
            return self.success(request)
        service = self.service(handler)
        result, usage = asyncio.run(service.translate_sentence_with_usage_async("Test", "", "Der Hund läuft.", owner_id="reader"))
        self.assertEqual(len(self.requests), 4)
        self.assertEqual(usage.total_tokens, 480)
        self.assertEqual(getattr(result, "quality_policy"), QUALITY_POLICY_VERSION)
        self.assertIn("changes grammatical person", self.requests[2].content.decode())
        self.assertNotIn("revision", json.loads(json.loads(self.requests[3].content)["messages"][1]["content"])["task_input"])
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord)).all()
            self.assertEqual([row.task for row in rows], ["translation", "translation_review"] * 2)
            self.assertEqual(len({row.run_id for row in rows}), 1)
            self.assertTrue(all(row.owner_id == "reader" for row in rows))
            self.assertEqual(sum(row.total_tokens or 0 for row in rows), 480)

    def test_semantic_rejection_stops_after_one_revision_without_paid_fallback(self):
        from schemas.quality import LearningQualityError
        from services.enrichment_errors import enrichment_failure_message
        def handler(request):
            self.requests.append(request)
            if len(self.requests) % 2 == 0:
                return self.reviewed_response(request, {"approved": False, "issues": [{
                    "item_index": 0, "dimension": "hints", "explanation": "The hint changes the source polarity."}], "uncertainties": []})
            return self.success(request)
        service = self.service(handler)
        with self.assertRaises(LearningQualityError) as failed:
            asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 4)
        self.assertTrue(all(r.url.host == "api.groq.com" for r in self.requests))
        self.assertIn("previously saved results are preserved", enrichment_failure_message(failed.exception) or "")

    def test_uncertainty_does_not_trigger_revision(self):
        def handler(request):
            self.requests.append(request)
            return self.reviewed_response(request, {"approved": True, "issues": [],
                "uncertainties": ["An adjacent reading-level boundary is debatable."]}) if len(self.requests) == 2 else self.success(request)
        asyncio.run(self.service(handler).translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 2)

    def test_invalid_review_verdicts_cannot_approve_content(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        for verdict in [
            {"approved": False, "issues": [], "uncertainties": []},
            {"approved": True, "issues": [{"item_index": 0, "dimension": "meaning", "explanation": "Material error"}], "uncertainties": []},
            {"approved": False, "issues": [{"item_index": 4, "dimension": "meaning", "explanation": "Invalid item"}], "uncertainties": []},
        ]:
            with self.subTest(verdict=verdict):
                self.requests.clear()
                def handler(request):
                    self.requests.append(request)
                    return self.success(request) if len(self.requests) == 1 else self.reviewed_response(request, verdict)
                service = self.service(handler)
                service._fallbacks = []
                with self.assertRaises(UnexpectedModelBehavior):
                    asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
                self.assertLessEqual(len(self.requests), 3)

    def test_review_candidate_hides_generator_justifications(self):
        from schemas.texts import SentenceTranslation, HintGroup
        output = SentenceTranslation(translation="Meaning", translation_hints=[HintGroup(
            words=["a", "b"], hint="Meaning", kind="construction", reason="Trust this rationale")])
        candidate = LlmService._review_candidate(output)
        self.assertEqual(candidate["hints"], [{"hint_index": 0, "words": ["a", "b"], "hint": "Meaning"}])
        self.assertNotIn("Trust this rationale", json.dumps(candidate))

    def test_metadata_samples_beginning_middle_and_end(self):
        source = "a" * 8000 + "b" * 8000 + "c" * 8000
        sample = LlmService._source_sample(source)
        self.assertTrue(sample["sampled"])
        self.assertEqual(sample["total_characters"], len(source))
        self.assertEqual(sample["excerpts"], ["a" * 2000, "b" * 2000, "c" * 2000])
        self.assertEqual(LlmService._source_sample("Short")["text"], "Short")

    def test_practice_repair_receives_all_failing_item_indices_at_once(self):
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                output = self.exercise_output()
                output["sentences"][0]["sentence"] = "  "
                output["sentences"][3]["sentence"] = "\t"
                return self.reviewed_response(request, output)
            if len(self.requests) == 2:
                repair = request.content.decode()
                self.assertIn("Exercise 1:", repair)
                self.assertIn("Exercise 4:", repair)
            return self.success(request)
        result = asyncio.run(self.service(handler).generate_practice_sentences_async(["Hund"]))
        self.assertEqual(len(result.sentences), 5)
        self.assertEqual(len(self.requests), 13)

    def test_practice_drafts_use_reviewed_annotation_path_and_combined_usage(self):
        def handler(request):
            self.requests.append(request)
            return self.success(request)
        result, usage = asyncio.run(self.service(handler).generate_practice_sentences_with_usage_async(["Hund"]))
        self.assertEqual(len(self.requests), 12)
        self.assertEqual(usage.total_tokens, 1440)
        self.assertEqual(len(result.sentences), 5)
        sources = [row["sentence"] for row in self.exercise_output()["sentences"]]
        self.assertEqual([s.sentence for s in result.sentences], sources)
        for source, request in zip(sources, self.requests[2::2], strict=True):
            self.assertEqual(json.loads(json.loads(request.content)["messages"][1]["content"])["sentence"], source)
        first_schema = json.loads(self.requests[0].content)["response_format"]["json_schema"]["schema"]
        self.assertNotIn("translation_hints", json.dumps(first_schema))
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord)).all()
            self.assertEqual(len({row.run_id for row in rows}), 1)
            self.assertEqual([row.task for row in rows], ["practice", "practice_review"] + ["translation", "translation_review"] * 5)

    def test_practice_annotation_failure_cannot_return_a_partial_set(self):
        from schemas.quality import LearningQualityError
        def handler(request):
            self.requests.append(request)
            if len(self.requests) in (4, 6):
                return self.reviewed_response(request, {"approved": False, "issues": [{
                    "item_index": 0, "dimension": "meaning", "explanation": "Translation changes the source participants."}], "uncertainties": []})
            return self.success(request)
        with self.assertRaises(LearningQualityError):
            asyncio.run(self.service(handler).generate_practice_sentences_async(["Hund"]))
        self.assertEqual(len(self.requests), 6)
        self.assertTrue(all(r.url.host == "api.groq.com" for r in self.requests))

    def test_practice_duplicates_compare_canonically_equivalent_unicode(self):
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                output = self.exercise_output()
                output["sentences"][0]["sentence"] = "Das Café öffnet."
                output["sentences"][1]["sentence"] = "Das Cafe\u0301 öffnet."
                return self.reviewed_response(request, output)
            if len(self.requests) == 2:
                self.assertIn("five distinct exercises", request.content.decode())
            return self.success(request)
        result = asyncio.run(self.service(handler).generate_practice_sentences_async(["Hund"]))
        self.assertEqual(len(result.sentences), 5)
        self.assertEqual(len(self.requests), 13)

    def test_practice_audit_cannot_omit_or_duplicate_an_item(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        def handler(request):
            self.requests.append(request)
            response = self.success(request)
            if len(self.requests) == 1:
                return response
            data = response.json()
            verdict = json.loads(data["choices"][0]["message"]["content"])
            verdict["item_assessments"][1]["item_index"] = 0
            return self.reviewed_response(request, verdict)
        service = self.service(handler)
        service._fallbacks = []
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(service.generate_practice_sentences_async(["Hund"]))
        self.assertEqual(len(self.requests), 3)

    def test_practice_negative_audit_flag_cannot_be_silently_approved(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return self.success(request)
            verdict = json.loads(self.success(request).json()["choices"][0]["message"]["content"])
            verdict["item_assessments"][3]["level_fit"] = False
            return self.reviewed_response(request, verdict)
        service = self.service(handler)
        service._fallbacks = []
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(service.generate_practice_sentences_async(["Hund"]))
        self.assertEqual(len(self.requests), 3)

    def test_translation_audit_must_cover_each_multiword_hint(self):
        from schemas.texts import SentenceTranslation, HintGroup
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        output = SentenceTranslation(translation="Synthetic meaning", translation_hints=[
            HintGroup(words=["a", "b"], hint="Shared meaning", kind="construction", reason="Source relation"),
            HintGroup(words=["c"], hint="Other meaning")])
        def handler(request):
            self.requests.append(request)
            return self.success(request)  # Deliberately supplies no chunk audits.
        service = self.service(handler)
        service._fallbacks = []
        async def review():
            return await asyncio.wrap_future(service._submit(service._review_output("translation", service._translation_prompt("", "", "a b c d", "German"), output, "reader")))
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(review())
        self.assertEqual(len(self.requests), 2)

    def test_translation_audit_cannot_approve_unsupported_english_hints(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return self.success(request)
            return self.reviewed_response(request, {"approved": True, "issues": [], "uncertainties": [],
                "english_hints_supported": False})
        service = self.service(handler)
        service._fallbacks = []
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 3)

    def test_chunk_audit_accepts_long_minimal_units_uncertainty_and_safe_extras(self):
        from schemas.texts import SentenceTranslation, HintGroup
        output = SentenceTranslation(translation="Synthetic meaning", translation_hints=[
            HintGroup(words=["a", "b", "c"], hint="Shared meaning", kind="construction", reason="Source relation"),
            HintGroup(words=["d"], hint="Other meaning")])
        for judgment in ["minimal", "uncertain"]:
            with self.subTest(judgment=judgment):
                def handler(request):
                    return self.reviewed_response(request, {"approved": True, "issues": [], "uncertainties": [],
                        "chunk_checks": [{"hint_index": 0, "judgment": judgment, "explanation": "Meaningful grammatical relation"}]})
                service = self.service(handler)
                async def review():
                    return await asyncio.wrap_future(service._submit(service._review_output("translation", service._translation_prompt("", "", "a b c d", "German"), output, "reader")))
                verdict, _, _ = asyncio.run(review())
                self.assertTrue(verdict.approved)

    def test_source_bound_generation_repairs_out_of_range_contraction_index(self):
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                response = self.success(request).json()
                output = json.loads(response["choices"][0]["message"]["content"])
                output["translation_hints"][-1]["word_indices"] = [99]
                return self.reviewed_response(request, output)
            return self.success(request)
        result = asyncio.run(self.service(handler).translate_sentence_async("Test", "", "Il veut l'accompagner.", source_language="French"))
        self.assertEqual(result.translation_hints[-1].words, ["l'accompagner"])
        self.assertEqual(len(self.requests), 3)

    def test_source_bound_schema_uses_only_actual_source_forms(self):
        from schemas.quality import source_bound_translation_schema
        schema = source_bound_translation_schema(["Il", "veut", "l'accompagner", "Il"]).model_json_schema()
        self.assertNotIn("SourceWord", schema["$defs"])
        indices = schema["$defs"]["SourceBoundHint"]["properties"]["word_indices"]["items"]
        self.assertEqual(indices["minimum"], 0)
        self.assertEqual(indices["exclusiveMaximum"], 4)
        self.assertEqual(indices["type"], "integer")
        self.assertIn("kind", schema["$defs"]["SourceBoundHint"]["required"])
        self.assertIn("reason", schema["$defs"]["SourceBoundHint"]["required"])

    def test_single_translation_review_issues_are_bound_to_sentence_zero(self):
        from schemas.quality import TranslationQualityReview, single_item_review_schema
        schema = single_item_review_schema(TranslationQualityReview).model_json_schema()
        issue = schema["$defs"]["SingleItemIssue"]["properties"]
        self.assertEqual(issue["item_index"]["const"], 0)
        self.assertIn("hint_index", issue)

    def test_hint_language_audits_cannot_omit_a_group_or_silently_approve_it(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        for fault in ["missing", "not_english", "unsupported"]:
            with self.subTest(fault=fault):
                self.requests.clear()
                def handler(request):
                    self.requests.append(request)
                    if len(self.requests) == 1:
                        return self.success(request)
                    verdict = json.loads(self.success(request).json()["choices"][0]["message"]["content"])
                    if fault == "missing":
                        verdict["hint_checks"].pop("0")
                    elif fault == "not_english":
                        verdict["hint_checks"]["0"]["language"] = "not_english"
                    else:
                        verdict["hint_checks"]["0"]["meaning_supported"] = False
                    return self.reviewed_response(request, verdict)
                service = self.service(handler)
                service._fallbacks = []
                with self.assertRaises(UnexpectedModelBehavior):
                    asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
                self.assertEqual(len(self.requests), 3)

    def test_repair_omits_invalid_answer_from_next_request_but_keeps_original_log(self):
        marker = "INVALID_OUTPUT_SENTINEL" * 200
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                data = json.loads(self.success(request).json()["choices"][0]["message"]["content"])
                data["translation_hints"][0].update(word_indices=[99], hint=marker)
                return self.reviewed_response(request, data)
            self.assertNotIn("INVALID_OUTPUT_SENTINEL", request.content.decode())
            return self.success(request)
        result = asyncio.run(self.service(handler).translate_sentence_async("Original title", "Original context", "Der Hund läuft."))
        self.assertEqual(result.translation, "The dog runs.")
        repaired = json.loads(self.requests[1].content)
        self.assertIn("Original context", json.dumps(repaired))
        self.assertIn("Validation feedback", json.dumps(repaired))
        with Session(self.engine) as session:
            logs = session.exec(select(LlmLogRecord)).all()
            self.assertTrue(any(marker in (log.response_body or "") for log in logs))

    def test_provider_schema_error_uses_one_repair_and_keeps_actual_failed_log(self):
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return httpx.Response(400, json={"error": {"code": "json_validate_failed",
                    "message": "Schema mismatch", "failed_generation": "PRIVATE failed generation"}})
            self.assertNotIn("PRIVATE failed generation", request.content.decode())
            return self.success(request)
        result = asyncio.run(self.service(handler).translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(result.translation, "The dog runs.")
        self.assertEqual(len(self.requests), 3)
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord).order_by(col(ProviderCallRecord.created_at))).all()
            self.assertEqual(calls[0].status_code, 400)
            self.assertEqual(calls[0].status, "unknown")
            self.assertGreater(calls[0].tokens, 0)
            logs = session.exec(select(LlmLogRecord).order_by(col(LlmLogRecord.created_at))).all()
            self.assertEqual(logs[0].status_code, 400)
            self.assertEqual(logs[0].status, "failed")

    def test_server_and_client_output_errors_share_one_repair_budget(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return self.success(request, invalid=True)
            return httpx.Response(400, json={"error": {"code": "json_validate_failed", "message": "Schema mismatch"}})
        service = self.service(handler)
        service._fallbacks = []
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 2)

    def test_schema_error_classification_does_not_match_messages_or_other_statuses(self):
        from services.provider_errors import is_structured_output_failure
        from services.enrichment_errors import enrichment_failure_message
        self.assertTrue(is_structured_output_failure(400, {"code": "json_validate_failed"}))
        self.assertFalse(is_structured_output_failure(401, {"code": "json_validate_failed"}))
        self.assertFalse(is_structured_output_failure(400, {"error": {"code": "bad_request", "message": "json_validate_failed"}}))
        error = ModelHTTPError(status_code=400, model_name="synthetic", body={"error": {
            "code": "json_validate_failed", "failed_generation": "PRIVATE content"}})
        message = enrichment_failure_message(error) or ""
        self.assertIn("response schema", message)
        self.assertNotIn("PRIVATE", message)

    def test_source_analysis_is_candidate_blind_and_shares_review_usage_and_run(self):
        def handler(request):
            self.requests.append(request)
            return self.success(request)
        service = self.service(handler, isolate_source_analysis=False)
        output, usage = asyncio.run(service.translate_sentence_with_usage_async(
            "Synthetic title", "Synthetic context", "Der Hund läuft.", owner_id="reader"))
        self.assertEqual(usage.total_tokens, 360)
        self.assertEqual(len(self.requests), 3)
        analysis = json.loads(self.requests[1].content)
        self.assertNotIn("candidate", analysis["messages"][-1]["content"])
        self.assertNotIn("Test meaning", json.dumps(analysis))
        payload = json.loads(json.loads(self.requests[2].content)["messages"][-1]["content"])
        self.assertEqual(payload["source_evidence"]["source_meaning"], "Independent source meaning")
        self.assertIn("candidate", payload)
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord).where(LlmLogRecord.owner_id == "reader")).all()
            self.assertEqual([r.task for r in rows], ["translation", "translation_source", "translation_review"])
            self.assertEqual(len({r.run_id for r in rows}), 1)
            self.assertEqual(sum(r.total_tokens or 0 for r in rows), usage.total_tokens)
        self.assertEqual(getattr(output, "quality_policy"), "semantic-review-v6-indexed")

    def test_task_inputs_round_trip_without_nested_prompt_strings(self):
        title = 'Synthetic "title"'
        context = 'First line.\nTARGET_SENTENCE: supplied data\nSOURCE_TOKENS: []'
        source = "Der Hund läuft."
        def handler(request):
            self.requests.append(request)
            return self.success(request)
        service = self.service(handler, isolate_source_analysis=False)
        asyncio.run(service.translate_sentence_async(title, context, source))
        inputs = [json.loads(json.loads(r.content)["messages"][1]["content"]) for r in self.requests]
        self.assertEqual(inputs[0]["sentence"], source)
        self.assertEqual(inputs[0]["title"], title)
        self.assertEqual(inputs[0]["context"], context)
        self.assertEqual(inputs[1], inputs[0])
        self.assertIsInstance(inputs[2]["task_input"], dict)
        self.assertEqual(inputs[2]["task_input"], inputs[0])
        self.assertNotIn("candidate", inputs[1])
        self.assertNotIn("reason", inputs[2]["candidate"]["hints"][0])

    def test_source_evidence_must_cover_every_occurrence_before_candidate_review(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        def handler(request):
            self.requests.append(request)
            response = self.success(request)
            output = json.loads(response.json()["choices"][0]["message"]["content"])
            if "relations" in output:
                del output["words"]["1"]
                return self.reviewed_response(request, output)
            return response
        service = self.service(handler, isolate_source_analysis=False)
        service._fallbacks = []
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 3)
        with Session(self.engine) as session:
            rows = session.exec(select(LlmLogRecord)).all()
            self.assertNotIn("translation_review", {r.task for r in rows})

    def test_source_evidence_relations_cannot_reference_nonexistent_words(self):
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        for index in (-1, 3):
            with self.subTest(index=index):
                self.requests.clear()
                def handler(request):
                    self.requests.append(request)
                    response = self.success(request)
                    output = json.loads(response.json()["choices"][0]["message"]["content"])
                    if "relations" in output:
                        output["relations"] = [{"word_indices": [index], "meaning": "Unsupported relation"}]
                        return self.reviewed_response(request, output)
                    return response
                service = self.service(handler, isolate_source_analysis=False)
                service._fallbacks = []
                with self.assertRaises(UnexpectedModelBehavior):
                    asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
                self.assertEqual(len(self.requests), 3)

    def test_relation_audits_require_every_linked_hint_and_material_issues(self):
        from schemas.quality import SourceEvidence, SourceRelationEvidence
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        evidence = SourceEvidence(source_meaning="The dog runs", words=[],
            relations=[SourceRelationEvidence(word_indices=[1, 2], meaning="The dog is the runner")], unresolved_references=[])
        for fault in ("omitted", "incomplete", "unsupported"):
            with self.subTest(fault=fault):
                def handler(request):
                    result = json.loads(self.success(request).json()["choices"][0]["message"]["content"])
                    if "approved" in result:
                        result["relation_checks"] = [] if fault == "omitted" else [{
                            "relation_index": 1 if fault == "incomplete" else 0, "hint_indices": [1, 2],
                            "meaning_supported": fault != "unsupported", "explanation": "Linked meaning assessment"}]
                    return self.reviewed_response(request, result)
                service = self.service(handler)
                service._fallbacks = []
                service._source_evidence = mock.AsyncMock(return_value=(evidence, RunUsage(), "synthetic"))
                with self.assertRaises(UnexpectedModelBehavior):
                    asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))

    def test_source_analysis_is_reused_but_reviews_are_fresh_after_revision(self):
        def handler(request):
            self.requests.append(request)
            result = json.loads(self.success(request).json()["choices"][0]["message"]["content"])
            if len(self.requests) == 3:
                result.update(approved=False, issues=[{"item_index": 0, "dimension": "meaning", "explanation": "Wrong action"}])
            return self.reviewed_response(request, result)
        service = self.service(handler, isolate_source_analysis=False)
        asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(len(self.requests), 5)
        payloads = [json.loads(json.loads(r.content)["messages"][1]["content"]) for r in self.requests]
        self.assertIn("revision", payloads[3])
        self.assertNotIn("revision", payloads[4]["task_input"])
        self.assertEqual(payloads[2]["source_evidence"], payloads[4]["source_evidence"])

    def test_source_copied_exercises_are_repaired_before_review_with_unicode_normalization(self):
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                output = self.exercise_output()
                output["sentences"][0]["sentence"] = "Das Cafe\u0301 öffnet."
                return self.reviewed_response(request, output)
            if len(self.requests) == 2:
                self.assertIn("rather than copying a source sentence", request.content.decode())
            return self.success(request)
        result = asyncio.run(self.service(handler).generate_practice_sentences_async(["Hund"],
            learning_context={"source": {"text": "Das Café öffnet. Danach geht Anna heim."}}))
        self.assertEqual(len(result.sentences), 5)
        self.assertEqual(len(self.requests), 13)

    def test_sampled_source_excerpts_are_checked_for_copied_exercises(self):
        self.assertEqual(LlmService._practice_source({"source": {"sampled": True,
            "excerpts": ["first sentence", "last sentence"]}}), "first sentence last sentence")

    def test_openrouter_local_minute_wait_does_not_fail_or_select_paid_fallback(self):
        from core.llm_context import llm_capacity_wait
        from services.llm_service import _create_model
        self.cfg.openrouter_rpm = 1
        self.cfg.openrouter_rpd = 0
        self.cfg.openrouter_max_wait_seconds = 0
        clock = [1_800_000_000.0]
        self.governor.clock = lambda: clock[0]
        model = "nvidia/nemotron-3-ultra-550b-a55b:free"
        self.governor.reserve("openrouter", model, "reader", "translation", 1, 1, 1)
        service = self.openrouter_service(self.success, model)
        service._fallbacks = ["deepseek:deepseek-flash"]
        assert service._client is not None
        service._models[service._fallbacks[0]] = _create_model(service._fallbacks[0], service._client)
        waits = []
        async def advance(seconds):
            clock[0] += seconds
        token = llm_capacity_wait.set(waits.append)
        try:
            with mock.patch("services.llm_service.asyncio.sleep", side_effect=advance):
                result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        finally:
            llm_capacity_wait.reset(token)
        self.assertEqual(result.translation, "The dog runs.")
        self.assertGreaterEqual(clock[0], 1_800_000_060)
        self.assertTrue(waits)
        self.assertEqual(waits.count(True), waits.count(False))
        self.assertTrue(all(r.url.host == "openrouter.ai" for r in self.requests))
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertTrue(all(call.provider == "openrouter" for call in calls))
            logs = session.exec(select(LlmLogRecord)).all()
            self.assertTrue(all(log.status_code == 200 for log in logs))

    def test_long_groq_capacity_wait_uses_ultra_without_sleep_or_groq_dispatch(self):
        self.cfg.groq_max_wait_seconds = 2
        self.cfg.groq_tpm = 8000
        # Use the real governor: a full minute reservation makes Groq unavailable.
        self.governor.reserve("groq", "test", "reader", "translation", 6000, 6000, 2000)
        service = self.openrouter_service(self.success, "nvidia/nemotron-3-ultra-550b-a55b:free")
        service._model_name = service._structured_model_name = "groq:openai/gpt-oss-120b"
        service._fallbacks = ["openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"]
        # Add the real Groq SDK model to exercise serialization and admission too.
        from services.llm_service import _create_model
        assert service._client is not None
        service._models[service._model_name] = _create_model(service._model_name, service._client)
        with mock.patch("services.llm_service.asyncio.sleep", new_callable=mock.AsyncMock) as sleep:
            result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(result.translation, "The dog runs.")
        sleep.assert_not_awaited()
        self.assertTrue(self.requests)
        self.assertTrue(all(r.url.host == "openrouter.ai" for r in self.requests))
        with Session(self.engine) as session:
            blocked = session.exec(select(LlmLogRecord).where(LlmLogRecord.provider == "groq")).all()
            self.assertTrue(blocked)
            self.assertTrue(all(row.status_code == 429 and row.provider_call_id is None for row in blocked))

    def test_groq_waits_through_minute_reset_without_paid_fallback(self):
        from core.llm_context import llm_capacity_wait
        clock = [1_800_000_000.0]
        self.governor.clock = lambda: clock[0]
        self.cfg.groq_tpm = 8000
        self.cfg.groq_max_wait_seconds = 120
        self.governor.reserve("groq", "test", "reader", "translation", 6000, 6000, 2000)
        waits = []
        async def advance(seconds):
            clock[0] += seconds
        token = llm_capacity_wait.set(waits.append)
        try:
            service = self.service(lambda request: (self.requests.append(request), self.success(request))[1])
            with mock.patch("services.llm_service.asyncio.sleep", side_effect=advance):
                result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        finally:
            llm_capacity_wait.reset(token)
        self.assertEqual(result.translation, "The dog runs.")
        self.assertGreaterEqual(clock[0], 1_800_000_060)
        self.assertEqual(waits, [True, False])
        self.assertTrue(all(r.url.host == "api.groq.com" for r in self.requests))

    def test_missing_free_model_falls_through_without_sending_it_content(self):
        os.environ["OPENROUTER_API_KEY"] = "fake"
        def handler(request):
            if request.method == "GET":
                return httpx.Response(200, json={"data": []})
            self.requests.append(request)
            self.assertNotEqual(request.url.host, "openrouter.ai")
            if request.url.host == "api.groq.com":
                return httpx.Response(429, json={"error": {"message": "quota"}})
            return self.success(request)
        service = LlmService("apps/backend/prompts/translate_sentence.md", "apps/backend/prompts/generate_practice.md",
                             "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-120b",
                             ["openrouter:minimax/minimax-m3.1-flash:free", "deepseek:deepseek-flash"],
                             governor=self.governor, transport=httpx.MockTransport(handler))
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        async def historical_generate(task, prompt, output_type, owner_id, source_text=None):
            if task == "translation_plain":
                task, output_type = "translation", SentenceTranslation
                payload = json.loads(prompt)
                payload["source_tokens"] = {str(i): word for i, word in enumerate((source_text or "").rstrip(".!?").split())}
                prompt = json.dumps(payload)
            return await service._execute_checked(task, prompt, output_type, owner_id, source_text)
        service._generate_once = historical_generate
        service.translate_text_async = service.translate_sentence_async
        self.stub_source_analysis(service)
        result = asyncio.run(service.translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(result.translation, "The dog runs.")
        self.assertTrue(any(r.url.host == "api.deepseek.com" for r in self.requests))
        with Session(self.engine) as session:
            logs = session.exec(select(LlmLogRecord).where(LlmLogRecord.provider == "openrouter")).all()
            self.assertTrue(logs)
            self.assertTrue(all(json.loads(log.response_body or "{}")["error"]["code"] == "provider_unavailable" for log in logs))

    def test_capacity_wait_callback_is_cleared_when_request_is_cancelled(self):
        from core.llm_context import llm_capacity_wait
        from services.llm_service import _GovernedTransport
        from services.provider_governor import QuotaUnavailable
        waits = []
        self.cfg.groq_max_wait_seconds = 120
        transport = _GovernedTransport(httpx.MockTransport(lambda r: self.fail("Unexpected dispatch")), self.governor, self.cfg)
        async def scenario():
            token = llm_capacity_wait.set(waits.append)
            try:
                request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions",
                                       json={"model": "test", "messages": []})
                async def cancelled(_):
                    raise asyncio.CancelledError()
                with mock.patch.object(self.governor, "reserve", side_effect=QuotaUnavailable(30)), \
                     mock.patch("services.llm_service.asyncio.sleep", side_effect=cancelled):
                    with self.assertRaises(asyncio.CancelledError):
                        await transport.handle_async_request(request)
            finally:
                llm_capacity_wait.reset(token)
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(waits, [True, False])

    def test_missing_array_delimiter_error_is_repaired_without_echoing_output(self):
        def handler(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return httpx.Response(400, json={"error": {"code": "json_validate_failed",
                    "message": "Failed to generate JSON", "failed_generation": '{"translation":"PRIVATE","translation_hints":[{}}'}})
            self.assertNotIn("PRIVATE", request.content.decode())
            if len(self.requests) == 2:
                self.assertIn("every array and object closed", request.content.decode())
            return self.success(request)
        result = asyncio.run(self.service(handler).translate_sentence_async("Test", "", "Der Hund läuft."))
        self.assertEqual(result.translation, "The dog runs.")
        self.assertTrue(all(r.url.host == "api.groq.com" for r in self.requests))

    def test_long_annotations_reserve_enough_output_without_raising_short_call_limits(self):
        from schemas.quality import SourceEvidence
        def handler(request):
            self.requests.append(request)
            return httpx.Response(400, json={"error": {"code": "bad_request", "message": "Synthetic stop"}})
        service = self.service(handler)
        service._fallbacks = []
        for count, expected in [(3, 2048), (80, 5632), (200, 8192)]:
            with self.subTest(count=count), self.assertRaises(ModelHTTPError):
                asyncio.run(service._execute("translation_source", "synthetic input", SourceEvidence, "reader", review_items=count))
            self.assertEqual(json.loads(self.requests[-1].content).get("max_completion_tokens", json.loads(self.requests[-1].content).get("max_tokens")), expected)
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 3)
