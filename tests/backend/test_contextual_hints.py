"""Immutable reference, occurrence coverage and separate acceptance dimensions."""

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from pydantic import ValidationError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/prototype_contextual_hints.py"
spec = importlib.util.spec_from_file_location("contextual_hints", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def hint(index, meaning):
    return {"word_indices": [index], "hint": meaning, "kind": "word", "reason": None}


def review_dict():
    return {
        "approved": False,
        "english_hints_supported": True,
        "hint_checks": [{"meaning_supported": True, "language": "english"}],
        "chunk_checks": [],
        "relation_checks": [],
        "issues": [
            {"dimension": "meaning", "explanation": "Reference nuance unresolved"}
        ],
    }


class ContextualHintsTests(unittest.TestCase):
    def test_output_cannot_rewrite_translation(self):
        schema = module.draft_schema("Die Blume.")
        with self.assertRaises(ValidationError):
            schema.model_validate(
                {
                    "translation": "Changed",
                    "translation_hints": [hint(0, "the"), hint(1, "flower")],
                }
            )
        draft = schema.model_validate(
            {"translation_hints": [hint(0, "the"), hint(1, "flower")]}
        )
        fixed = "The flower.\nStill here."
        self.assertEqual(
            module.bind_fixed("Die Blume.", fixed, draft).translation, fixed
        )

    def test_missing_duplicate_and_out_of_range_occurrences_fail(self):
        schema = module.draft_schema("Die Blume.")
        for groups in [
            [hint(0, "the")],
            [hint(0, "the"), hint(0, "flower")],
            [hint(-1, "the"), hint(1, "flower")],
            [hint(0, "the"), hint(2, "flower")],
        ]:
            with self.subTest(groups=groups), self.assertRaises(ValidationError):
                schema.model_validate({"translation_hints": groups})

    def test_plain_phrase_is_not_allowed_to_pose_as_single_word(self):
        schema = module.draft_schema("Die Blume.")
        with self.assertRaises(ValidationError):
            schema.model_validate(
                {
                    "translation_hints": [
                        {
                            "word_indices": [0, 1],
                            "hint": "the flower",
                            "kind": "word",
                            "reason": None,
                        }
                    ]
                }
            )

    def test_hint_pass_is_not_full_translation_approval(self):
        review = review_dict()
        self.assertTrue(module.hints_pass(review))
        self.assertFalse(review["approved"])
        for key, value in [
            ("chunk_checks", [{"judgment": "overgrouped"}]),
            ("hint_checks", [{"meaning_supported": False, "language": "english"}]),
            ("relation_checks", [{"meaning_supported": False}]),
            ("issues", [{"dimension": "hints"}]),
        ]:
            bad = {**review, key: value}
            with self.subTest(key=key):
                self.assertFalse(module.hints_pass(bad))

    def test_reference_is_withheld_from_source_analysis_and_cannot_be_revised(self):
        async def check():
            captured = []

            class Service:
                def _translation_prompt(self, title, context, source, language):
                    return json.dumps(
                        {
                            "sentence": source,
                            "context": context,
                            "source_tokens": {"0": "Die", "1": "Blume"},
                        }
                    )

                def _input_json(self, data):
                    return json.dumps(data)

                async def _source_evidence(self, prompt, owner):
                    self_input = json.loads(prompt)
                    captured.append(("source", self_input))
                    return SimpleNamespace(model_dump=lambda: {}), None, None

                async def _execute(self, task, prompt, schema, owner):
                    captured.append(("generation", json.loads(prompt)))
                    return (
                        schema.model_validate(
                            {"translation_hints": [hint(0, "the"), hint(1, "flower")]}
                        ),
                        None,
                        "fake",
                    )

                async def _review_output(
                    self, task, prompt, candidate, owner, evidence
                ):
                    captured.append(("critic", json.loads(prompt)))
                    self_review = review_dict()
                    return (
                        SimpleNamespace(model_dump=lambda: self_review, approved=False),
                        None,
                        "fake",
                    )

            row = {"attempts": []}
            case = {"source": "Die Blume.", "fixed_translation": "The flower."}
            await module.evaluate_case(
                Service(), case, {"context": "Die Blume."}, row, lambda: None
            )
            self.assertEqual(row["status"], "hints_pass")
            self.assertFalse(row["attempts"][0]["whole_output_review_approved"])
            self.assertNotIn("fixed_translation", captured[0][1])
            self.assertEqual(captured[1][1]["fixed_translation"], "The flower.")
            self.assertNotIn("fixed_translation", captured[2][1])
            self.assertEqual(
                row["attempts"][0]["candidate"]["translation"], "The flower."
            )

        asyncio.run(check())
