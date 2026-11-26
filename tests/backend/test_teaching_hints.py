"""Curated linguistic acceptance examples and semantic pipeline integration."""
import json
from pathlib import Path
import unittest

from schemas.optional_hints import LinkedGroupHints
from services.hint_validation import bind_group_hints

CASES = json.loads((Path(__file__).parents[1] / "fixtures/teaching-hints.json").read_text())

class TeachingHintCases(unittest.TestCase):
    def test_reported_and_unseen_cases_have_complete_teaching_units(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                hints = bind_group_hints(case["source"], LinkedGroupHints.model_validate(case["draft"]))
                for hint in hints:
                    if not hint.available:
                        self.assertEqual(case["id"], "reported-2")
                        self.assertEqual(hint.words, ["an"])
                        self.assertTrue(hint.reason)
                        continue
                    assert hint.alignment is not None
                    if hint.alignment.mode == "links":
                        self.assertEqual({i for link in hint.alignment.links for i in link.source_indices}, set(hint.source_indices or []))
        greeting = bind_group_hints(CASES[0]["source"], LinkedGroupHints.model_validate(CASES[0]["draft"]))
        self.assertEqual(next(h.hint for h in greeting if h.words == ["guten"]), "good")
        self.assertEqual(next(h.hint for h in greeting if h.words == ["schönen"]), "lovely")
        fourth = bind_group_hints(CASES[3]["source"], LinkedGroupHints.model_validate(CASES[3]["draft"]))
        self.assertEqual(next(h.hint for h in fourth if h.words == ["dass"]), "that")
        self.assertEqual(next(h.hint for h in fourth if "mich" in h.words), "I'm glad")

    def test_contraction_cannot_mix_linked_and_unlinked_characters(self):
        for apostrophe in ("'", "’"):
            contraction = f"I{apostrophe}m"
            draft = LinkedGroupHints.model_validate({"translation_hints": [{
                "word_indices": [0, 1], "hint": contraction + " glad", "mode": "links",
                "english_spans": [{"text": "I", "word_indices": []},
                                  {"text": apostrophe + "m", "word_indices": [0]},
                                  {"text": " glad", "word_indices": [1]}],
            }]})
            with self.assertRaisesRegex(ValueError, "one shared source mapping"):
                bind_group_hints("Bin froh", draft)

    def test_uppercase_indefinite_article_is_a_valid_gloss(self):
        result = bind_group_hints("Einen", LinkedGroupHints.model_validate({"translation_hints":[
            {"word_indices":[0], "hint":"A", "mode":"links", "english_spans":[{"text":"A", "word_indices":[0]}]}]}))
        self.assertEqual(result[0].hint, "A")

    def test_unclear_source_is_explicit_instead_of_borrowing_the_name_gloss(self):
        result = bind_group_hints("an Marlin Holt", LinkedGroupHints.model_validate({"translation_hints":[
            {"word_indices":[0], "hint":"", "mode":"unit", "english_spans":[], "source_issue":"Stray preposition before the name; check the source."},
            {"word_indices":[1,2], "hint":"Marlin Holt", "mode":"unit", "english_spans":[]}]}))
        self.assertFalse(result[0].available)
        self.assertEqual(result[0].hint, "")
        self.assertIn("Stray preposition", result[0].reason or "")
        self.assertEqual(result[1].hint, "Marlin Holt")
        self.assertIsNone(result[0].alignment)
        with self.assertRaisesRegex(ValueError, "ordered source IDs"):
            bind_group_hints("an Name", LinkedGroupHints.model_validate({"translation_hints":[
                {"word_indices":[1,0], "hint":"", "mode":"unit", "english_spans":[], "source_issue":"Unclear wording"}]}))
