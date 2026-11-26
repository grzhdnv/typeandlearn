"""Real routes, durable queue, failure isolation, priority and stale-write protection."""
import unittest
from unittest import mock

from sqlalchemy import Engine
import test_simple_generation as sdk_fixtures
import test_text_api as fixtures
from schemas.optional_hints import GroupHints
from schemas.texts import SentenceTranslation, PracticeSentencesResponse, HintGroup
from services.hint_validation import bind_group_hints, source_tokens


class OptionalHintsTests(unittest.TestCase):
    llm: mock.Mock
    client: fixtures.testclient.TestClient
    worker: fixtures.Worker
    job_repo: fixtures.job_repository.JobRepository

    setUp = fixtures.TextApiTests.setUp

    def prepare(self, source="Sie ruft an. Der Hund läuft."):
        self.llm.translate_text_async = mock.AsyncMock(return_value=SentenceTranslation(
            translation="Saved English.", translation_hints=[]))
        self.llm.generate_practice_sentences_async.return_value = PracticeSentencesResponse(sentences=[])
        self.llm.generate_hints_async = mock.AsyncMock(side_effect=lambda source, *_: [HintGroup(words=source_tokens(source), hint="whole meaning", kind="group")])
        response = self.client.post("/texts", json={"text": source, "language": "German", "title": "Synthetic", "author": "Test", "difficulty_level": "A1"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def data(self, ident):
        return self.client.get(f"/texts/{ident}").json()["data"]

    def test_translation_ready_before_hints_failure_retry_and_revisit_reuse(self):
        ident = self.prepare("Sie ruft an.")
        self.worker.process_one_job()
        data = self.data(ident)
        self.assertEqual(data["status"], "processed")
        sentence = data["original_paragraphs"][0]["sentences"][0]
        self.assertEqual((sentence["translation"], sentence["translation_hints"], sentence["hint_status"]), ("Saved English.", [], "queued"))
        self.llm.generate_hints_async.side_effect = RuntimeError("Synthetic malformed hints")
        self.worker.process_one_job()
        after = self.data(ident)
        self.assertEqual(after["status"], "processed")
        self.assertEqual(after["original_paragraphs"][0]["sentences"][0]["hint_status"], "failed")
        # Visiting again neither retries a failure nor adds duplicate work.
        for _ in range(2):
            self.client.post(f"/texts/{ident}/hints", json={"sentence_index": 0})
        self.assertFalse(self.worker.process_one_job())
        self.llm.generate_hints_async.side_effect = None
        self.llm.generate_hints_async.return_value = [HintGroup(words=["Sie", "ruft", "an"], hint="She calls", kind="group")]
        self.client.post(f"/texts/{ident}/hints", json={"sentence_index": 0, "retry": True})
        self.worker.process_one_job()
        sentence = self.data(ident)["original_paragraphs"][0]["sentences"][0]
        self.assertEqual(sentence["hint_status"], "ready")
        self.assertEqual(sentence["translation"], "Saved English.")
        self.client.post(f"/texts/{ident}/hints", json={"sentence_index": 0})
        self.assertFalse(self.worker.process_one_job())
        self.assertEqual(self.llm.translate_text_async.await_count, 1)
        self.assertEqual(self.llm.generate_hints_async.await_count, 2)

    def test_corrupt_translation_never_reaches_storage_or_hint_jobs(self):
        ident = self.prepare("Der Hund läuft.")
        self.llm.translate_text_async.return_value = SentenceTranslation(translation="E", translation_hints=[])
        self.worker.process_one_job()
        data = self.data(ident)
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["translation"], "")
        self.assertTrue(all(j.task_type == "process_text" for j in self.job_repo.load_jobs_by_text(ident, "owner_local_default")))
        self.llm.generate_hints_async.assert_not_awaited()

    def test_practice_request_deduplicates_promotes_and_beats_queued_source(self):
        ident = self.prepare()
        self.worker.process_one_job()
        other = self.prepare("Die Katze schläft.")
        for _ in range(3):
            self.assertEqual(self.client.post(f"/texts/{ident}/hints", json={"sentence_index": 0}).status_code, 200)
        jobs = self.job_repo.load_jobs_by_text(ident, "owner_local_default")
        hints = [j for j in jobs if j.task_type == "practice_hints"]
        self.assertEqual(len(hints), 2)
        self.worker.process_one_job()
        self.assertEqual(self.llm.generate_hints_async.await_count, 1)
        self.assertEqual(self.data(other)["status"], "processing")

    def test_interactive_hint_is_served_between_source_translations(self):
        ident = self.prepare()
        service = self.worker.text_service
        service._translation_concurrency = 1
        repo = service._repository
        update = repo.update_sentence
        events = []
        async def translate(**kwargs):
            events.append("translation")
            return SentenceTranslation(translation="Saved English.", translation_hints=[])
        self.llm.translate_text_async.side_effect = translate
        def save(row):
            result = update(row)
            repo.queue_hints(ident, "owner_local_default", target_type="original", sentence_index=0)
            return result
        async def hints(source, *_):
            events.append("hints")
            return [HintGroup(words=source_tokens(source), hint="meaning", kind="group")]
        self.llm.generate_hints_async.side_effect = hints
        with mock.patch.object(repo, "update_sentence", side_effect=save):
            self.worker.process_one_job()
        self.assertEqual(events[:3], ["translation", "hints", "translation"])
        self.assertEqual(self.data(ident)["status"], "processed")

    def test_background_waits_for_source_work_and_requests_are_owner_scoped(self):
        ident = self.prepare()
        self.worker.process_one_job()
        self.prepare("Die Katze schläft.")
        self.worker.process_one_job()
        self.llm.generate_hints_async.assert_not_awaited()
        self.assertEqual(self.client.post("/texts/999999/hints", json={"sentence_index": 0}).status_code, 404)
        self.assertEqual(self.client.post(f"/texts/{ident}/hints", json={"sentence_index": 100}).status_code, 404)
        self.assertEqual(self.client.post(f"/texts/{ident}/hints", json={"sentence_index": -1}).status_code, 422)

    def test_stale_hint_response_cannot_overwrite_translation_or_existing_hints(self):
        ident = self.prepare("Sie ruft an.")
        self.worker.process_one_job()
        repo = self.worker.text_service._repository
        row = repo.load_sentences(ident, "owner_local_default")[0]
        payload = {"target_type": "original", "sentence_id": row.id}
        snapshot = repo.hint_snapshot(ident, "owner_local_default", payload)
        assert snapshot is not None
        row.translation = "Edited translation"
        repo.update_sentence(row)
        repo.save_hints(ident, "owner_local_default", payload, snapshot[0], snapshot[1], [HintGroup(words=["Sie"], hint="stale")])
        after = repo.load_sentences(ident, "owner_local_default")[0]
        self.assertEqual(after.translation, "Edited translation")
        self.assertEqual(after.translation_hints, [])
        self.assertIsNone(repo.hint_snapshot(ident, "another-owner", payload))

    def test_whole_group_protocol_has_no_english_alignment(self):
        draft = GroupHints.model_validate({"translation_hints": [
            {"word_indices": [1, 2], "hint": "calls"}, {"word_indices": [0], "hint": "she"}]})
        hints = bind_group_hints("Sie ruft an.", draft)
        self.assertEqual([(h.words, h.hint) for h in hints], [(["Sie"], "she"), (["ruft", "an"], "calls")])
        for groups in [[{"word_indices": [0], "hint": "she"}], [{"word_indices": [0, 1, 2], "hint": "[1:She calls]"}]]:
            with self.assertRaises(ValueError):
                bind_group_hints("Sie ruft an.", GroupHints.model_validate({"translation_hints": groups}))


class OptionalHintSdkTests(unittest.TestCase):
    requests: list
    engine: Engine

    setUp = sdk_fixtures.SimpleGenerationTests.setUp
    service = sdk_fixtures.SimpleGenerationTests.service

    def test_plain_translation_and_group_hints_are_independent_accounted_calls(self):
        import asyncio
        from sqlmodel import Session, select
        from models.providers import ProviderCallRecord
        llm = self.service()
        translated = asyncio.run(llm.translate_text_async("Synthetic", "", "Der Hund läuft.", "reader"))
        self.assertEqual(translated.translation, "The dog runs.")
        self.assertEqual(translated.translation_hints, [])
        self.assertEqual(len(self.requests), 1)
        hints = asyncio.run(llm.generate_hints_async("Der Hund läuft.", translated.translation, "German", "reader"))
        self.assertEqual([h.words for h in hints], [["Der"], ["Hund"], ["läuft"]])
        self.assertTrue(all("[" not in h.hint for h in hints))
        self.assertEqual(len(self.requests), 2)
        import json
        payload = json.loads(self.requests[-1].content)
        user = json.loads(next(m["content"] for m in payload["messages"] if m["role"] == "user"))
        self.assertEqual(user["grammar_evidence"]["status"], "predicted")
        self.assertIn("morphology", user["grammar_evidence"]["tokens"][0])
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual(len(calls), 2)
            self.assertTrue(all(c.cost_microusd == 0 for c in calls))

    def test_jev_repair_runs_through_the_normal_generation_entry_point(self):
        import asyncio
        import json
        import httpx
        from pydantic import SecretStr
        from services.jev_hints import JevHintReviewer

        llm = self.service()
        original = sdk_fixtures.historical.LlmProviderFallbackTests.success
        def generate(request, invalid=False):
            response = original(request, invalid)
            body = json.loads(request.content)
            prompt = json.loads(next(m["content"] for m in body["messages"] if m["role"] == "user"))
            if "revision" not in prompt:
                return response
            self.assertEqual([g["previous"]["word_indices"] for g in prompt["revision"]["groups"]], [[2]])
            result = response.json()
            call = result["choices"][0]["message"]["tool_calls"][0]["function"]
            call["arguments"] = json.dumps({"translation_hints": [
                {"word_indices": [2], "hint": "runs", "mode": "unit", "english_spans": []}]})
            return httpx.Response(200, json=result)

        def judge(request):
            payload = json.loads(request.content)
            entries = json.loads(payload["state"])["groups"]
            answers = {key: {"type": "choice", "confidence": .96,
                "choice": "meaning" if key == "group_2" and entry["gloss"] != "runs" else "adequate"}
                for key, entry in entries.items()}
            for key, entry in entries.items():
                answers["adequacy_" + key] = {"type": "noul", "noul": .1 if answers[key]["choice"] == "meaning" else .95}
            return httpx.Response(200, json={"answers": answers})
        llm.hint_reviewer = JevHintReviewer(SecretStr("fixture"), .5, transport=httpx.MockTransport(judge))
        with mock.patch.object(sdk_fixtures.historical.LlmProviderFallbackTests, "success", side_effect=generate):
            hints = asyncio.run(llm.generate_hints_async("Der Hund läuft.", "The dog runs.", "German", "reader"))
        self.assertEqual([h.hint for h in hints], ["meaning", "meaning", "runs"])
        self.assertEqual(len(self.requests), 2)

    def test_single_character_translation_is_repaired_before_return(self):
        import asyncio
        llm = self.service(corrupt_first=True)
        translated = asyncio.run(llm.translate_text_async("Synthetic", "", "Der Hund läuft.", "reader"))
        self.assertEqual(translated.translation, "The dog runs.")
        self.assertEqual(len(self.requests), 2)

    def test_single_character_hint_is_repaired_before_return(self):
        import asyncio
        llm = self.service(corrupt_first=True)
        hints = asyncio.run(llm.generate_hints_async("Der Hund läuft.", "The dog runs.", "German", "reader"))
        self.assertTrue(all(h.hint == "meaning" for h in hints))
        self.assertEqual(len(self.requests), 2)

    def test_repeated_corrupt_translation_fails_after_bounded_repair(self):
        import asyncio
        from pydantic_ai.exceptions import UnexpectedModelBehavior
        llm = self.service(corrupt_always=True)
        with self.assertRaises(UnexpectedModelBehavior):
            asyncio.run(llm.translate_text_async("Synthetic", "", "Der Hund läuft.", "reader"))
        self.assertEqual(len(self.requests), 2)


class DegenerateOutputTests(unittest.TestCase):
    def test_provider_schema_has_no_regex_constraint(self):
        from schemas.optional_hints import PlainTranslation, GroupHint
        self.assertNotIn("pattern", str(PlainTranslation.model_json_schema()))
        self.assertNotIn("pattern", str(GroupHint.model_json_schema()))

    def test_translation_rejects_recorded_single_characters_and_non_english(self):
        from schemas.optional_hints import PlainTranslation, validate_translation_text
        for value in ["E", "I", "a", "這", " "]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                draft = PlainTranslation(translation=value)
                validate_translation_text("Der Hund läuft schnell.", draft.translation)
        self.assertEqual(validate_translation_text("Ich", "I"), "I")
        self.assertEqual(validate_translation_text("Hör damit auf!", "Stop!"), "Stop!")
        self.assertEqual(validate_translation_text("Hund", "dog"), "dog")

    def test_hints_reject_recorded_placeholders_but_allow_articles_and_pronouns(self):
        for source, text in [("wichtigsten", "m"), ("sein Chef", "n"), ("eines der wichtigsten", "a"), ("Fall", "案")]:
            draft = GroupHints.model_validate({"translation_hints": [{"word_indices": list(range(len(source.split()))), "hint": text}]})
            with self.subTest(text=text), self.assertRaises(ValueError):
                bind_group_hints(source, draft)
        for source, text in [("ein", "a"), ("ich", "I"), ("X", "X")]:
            hints = bind_group_hints(source, GroupHints.model_validate({"translation_hints": [{"word_indices": [0], "hint": text}]}))
            self.assertEqual(hints[0].hint, text)
