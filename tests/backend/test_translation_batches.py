"""Bounded paragraph plans, independent validation and actual SDK batch accounting."""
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
from core.settings import Settings
from models.llm_logs import LlmLogRecord
from models.providers import ProviderCallRecord
from repositories.cache_repository import CacheRepository
from repositories.job_repository import JobRepository
from repositories.text_repository import TextRepository
from schemas.texts import PracticeSentencesResponse
from services.preprocessing_service import PreprocessingService
from services.text_service import TextService
from services.hint_validation import source_tokens
from services.llm_service import LlmService
from services.provider_governor import ProviderGovernor
from services.translation_batches import BatchAnnotations, BatchSentence, batch_payload, decode_batch, output_budget, plan_batches

MODEL = "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"


def annotation(item):
    return {"sentence_id": item.sentence_id, "translation": f"Translation {item.sentence_id}.",
            "translation_hints": [{"word_indices": [i], "hint": "[1:meaning]"}
                                  for i, _ in enumerate(source_tokens(item.text))]}


def plan(items, **limits):
    paragraphs = {p: " ".join(s.text for s in items if s.paragraph_id == p) for p in {s.paragraph_id for s in items}}
    return plan_batches(items, "Title", "Context", paragraphs, "German",
                        max_input_tokens=limits.get("inputs", 6000),
                        max_request_bytes=limits.get("bytes", 32000),
                        max_output_tokens=limits.get("outputs", 8192))


class BatchPlannerTests(unittest.TestCase):
    def test_paragraphs_are_preferred_and_more_than_five_short_sentences_can_share(self):
        items = [BatchSentence(i, i // 8, "Der Hund läuft.") for i in range(16)]
        batches = plan(items)
        self.assertEqual([[s.sentence_id for s in b] for b in batches], [list(range(8)), list(range(8, 16))])

    def test_long_paragraph_splits_by_output_budget_without_dropping_sentences(self):
        items = [BatchSentence(i, 0, " ".join(["Wort"] * 40) + ".") for i in range(7)]
        batches = plan(items)
        self.assertGreater(len(batches), 1)
        self.assertEqual([s for b in batches for s in b], items)
        self.assertTrue(all(output_budget(b) <= 8192 for b in batches if len(b) > 1))
        self.assertTrue(all(len(b) <= 2 for b in batches))

    def test_short_adjacent_paragraphs_combine_but_not_across_missing_paragraph(self):
        items = [BatchSentence(0, 0, "Hallo Welt."), BatchSentence(1, 1, "Guten Morgen."), BatchSentence(2, 3, "Bis bald.")]
        self.assertEqual([len(b) for b in plan(items)], [2, 1])

    def test_input_byte_and_token_limits_split_at_sentence_boundaries(self):
        items = [BatchSentence(i, 0, "SeltenesWortMitVielenBuchstaben" * 20) for i in range(10)]
        self.assertGreater(len(plan(items, bytes=14000)), 1)
        self.assertGreater(len(plan(items, inputs=4000)), 1)
        self.assertEqual([s for b in plan(items, bytes=1000) for s in b], items)

    def test_oversized_sentence_stays_whole_and_full_paragraph_context_is_bounded(self):
        item = BatchSentence(5, 0, "Wort " * 200)
        self.assertEqual(plan([item], outputs=2048), [[item]])
        payload = batch_payload([item], "Title", "Context", {0: "Context " * 10000}, "German")
        self.assertEqual(payload["sentences"][0]["sentence"], item.text)
        self.assertLess(len(payload["paragraphs"]["0"]), 4100)

    def test_independent_decode_keeps_valid_reordered_items_and_rejects_bad_coverage(self):
        items = [BatchSentence(i, 0, "Der Hund läuft.") for i in range(3)]
        entries = [annotation(s) for s in reversed(items)]
        entries[1]["translation_hints"][0]["word_indices"] = [999]
        entries.append({**annotation(items[0]), "sentence_id": 999})
        result = decode_batch(BatchAnnotations.model_validate({"sentences": entries}), items)
        self.assertEqual(set(result.translations), {0, 2})
        self.assertEqual(result.failed_ids, {1})
        self.assertEqual(result.translations[0].translation, "Translation 0.")
        self.assertEqual(result.translations[0].translation_hints[0].words, ["Der"])

    def test_duplicate_missing_blank_and_cross_sentence_indices_fail_independently(self):
        items = [BatchSentence(0, 0, "Ja."), BatchSentence(1, 0, "Der Hund läuft."), BatchSentence(2, 0, "Nein.")]
        duplicate = annotation(items[0])
        bad = annotation(items[1])
        bad["translation"] = " "
        result = decode_batch(BatchAnnotations.model_validate({"sentences": [duplicate, duplicate, bad]}), items)
        self.assertEqual(result.translations, {})
        self.assertEqual(result.failed_ids, {0, 1, 2})
        bad = annotation(items[0])
        bad["translation_hints"][0]["word_indices"] = [1]
        result = decode_batch(BatchAnnotations.model_validate({"sentences": [bad, annotation(items[1]), annotation(items[2])]}), items)
        self.assertEqual(set(result.translations), {1, 2})


class BatchSdkTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"OPENROUTER_API_KEY": "fake"}, clear=True))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(f"sqlite:///{directory}/batch.sqlite", connect_args={"check_same_thread": False})
        SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.cfg = Settings(openrouter_rpm=100, daily_token_limit=1000000)
        self.items = [BatchSentence(3, 0, "Der Hund läuft."), BatchSentence(8, 0, "Die Katze schläft.")]
        self.requests = []
        self.outputs = None
        self.fail_first = False

    def service(self, *, governed=True):
        def handler(request):
            if request.method == "GET":
                return httpx.Response(200, json={"data": [{"id": MODEL.split(":", 1)[1],
                    "pricing": {"prompt": "0", "completion": "0"},
                    "supported_parameters": ["tools", "tool_choice", "reasoning"]}]})
            self.requests.append(request)
            body = json.loads(request.content)
            self.assertLessEqual(len(request.content), self.cfg.llm_max_request_bytes)
            self.assertEqual(body["reasoning"], {"enabled": False})
            tool = body["tools"][0]["function"]
            entries = self.outputs if self.outputs is not None else [annotation(s) for s in reversed(self.items)]
            output = {"sentences": entries} if not (self.fail_first and len(self.requests) == 1) else {"sentences": "malformed"}
            return httpx.Response(200, json={"id": "batch", "object": "chat.completion", "created": 1,
                "model": body["model"], "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": None, "tool_calls": [{"id": "batch", "type": "function",
                    "function": {"name": tool["name"], "arguments": json.dumps(output)}}]}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80, "total_tokens": 180}})
        service = LlmService(str(self.cfg.translation_prompt_file), "apps/backend/prompts/generate_practice.md",
                             MODEL, MODEL, [], governor=ProviderGovernor(self.engine, self.cfg) if governed else None, transport=httpx.MockTransport(handler))
        self.addCleanup(lambda: asyncio.run(service.aclose()))
        return service

    def run_batch(self):
        return asyncio.run(self.service().translate_batch_async("Title", "Context", self.items,
            {0: "Der Hund läuft. Die Katze schläft. Ein weiterer Kontextsatz."}, owner_id="reader"))

    def test_two_sentences_use_one_request_with_context_ids_and_accounting(self):
        result = self.run_batch()
        self.assertEqual(set(result.translations), {3, 8})
        self.assertEqual(len(self.requests), 1)
        prompt = json.loads(next(m["content"] for m in json.loads(self.requests[0].content)["messages"] if m["role"] == "user"))
        self.assertEqual([s["sentence_id"] for s in prompt["sentences"]], [3, 8])
        self.assertIn("weiterer Kontextsatz", prompt["paragraphs"]["0"])
        self.assertEqual(list(prompt["sentences"][1]["source_tokens"]), ["0", "1", "2"])
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual([(c.task, c.tokens) for c in calls], [("translation_batch", 180)])
            self.assertEqual(len(session.exec(select(LlmLogRecord)).all()), 1)

    def test_bad_item_does_not_repair_or_discard_valid_sibling(self):
        self.outputs = [annotation(s) for s in self.items]
        self.outputs[1]["translation_hints"][0]["word_indices"] = [99]
        result = self.run_batch()
        self.assertEqual(set(result.translations), {3})
        self.assertEqual(result.failed_ids, {8})
        self.assertEqual(len(self.requests), 1)

    def run_worker_flow(self, governed):
        self.items = [BatchSentence(0, 0, "Der Hund läuft."), BatchSentence(1, 0, "Die Katze schläft."),
                      BatchSentence(2, 1, "Das Kind lacht."), BatchSentence(3, 1, "Der Vogel singt.")]
        llm = self.service(governed=governed)
        # Experimental batch behavior is tested explicitly; normal app use is singleton.
        self.enterContext(patch.object(LlmService, "supports_sentence_batches", property(lambda _: True)))
        llm.generate_practice_sentences_async = AsyncMock(return_value=PracticeSentencesResponse(sentences=[]))
        dictionary = Mock()
        dictionary.translate_word.return_value = "Saved definition"
        repository = TextRepository(self.engine)
        cache = CacheRepository(self.engine)
        service = TextService(repository, llm, PreprocessingService(), dictionary,
                              job_repository=JobRepository(self.engine), cache_repository=cache,
                              daily_token_limit=1000000, prompt_version="batch-test", durable_workflow=False)
        source = "Der Hund läuft. Die Katze schläft.\n\nDas Kind lacht. Der Vogel singt."
        for _ in range(2):
            record = service.upload(source, "reader", language="German", title="Batch test",
                                    author="Synthetic", category="Test", difficulty_level="A1")
            assert record.id is not None
            service.process_pending_text(record.id, "reader")
            data = service.get_one(str(record.id), "reader")
            self.assertEqual(data.status, "processed")
            self.assertEqual(data.source_text, source)
            self.assertEqual([sentence.translation for p in data.original_paragraphs for sentence in p.sentences],
                             ["Translation 0.", "Translation 1.", "Translation 2.", "Translation 3."])
            self.assertEqual([len(p.sentences) for p in data.original_paragraphs], [2, 2])
            self.assertEqual([p.sentences[0].index for p in data.original_paragraphs], [0, 0])
        # First import is one real SDK request; second resolves both sentences
        # independently from the paragraph-context cache before planning any work.
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(cache.get_daily_token_usage("reader"), 180)

    def test_real_preparation_sdk_save_and_sentence_cache_reuse_without_double_accounting(self):
        self.run_worker_flow(governed=True)

    def test_batch_usage_is_recorded_once_when_transport_accounting_is_unavailable(self):
        self.run_worker_flow(governed=False)

    def test_malformed_batch_has_only_the_existing_bounded_format_repair(self):
        self.fail_first = True
        result = self.run_batch()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(set(result.translations), {3, 8})
