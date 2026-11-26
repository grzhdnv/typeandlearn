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
