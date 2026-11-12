"""Target-adjacent context selection is bounded and independent of distant text."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/backend"))
from services.translation_context import nearby_context
from services.hint_validation import bind_simple_translation
from schemas.quality import SimpleIndexedTranslation


class TranslationContextTests(unittest.TestCase):
    def test_only_immediate_neighbors_are_included(self):
        sentences = ["Remote opening.", "Anna arrives.", "She sits.", "Paul leaves.", "Remote ending."]
        context = nearby_context(sentences, 2)
        self.assertEqual(context, "Before target: Anna arrives.\nAfter target: Paul leaves.")
        self.assertNotIn("She sits.", context)
        self.assertNotIn("Remote", context)

    def test_boundaries_singletons_and_repeated_identical_targets(self):
        self.assertEqual(nearby_context(["Only target."], 0), "")
        self.assertEqual(nearby_context(["First.", "Second."], 0), "After target: Second.")
        self.assertEqual(nearby_context(["First.", "Second."], 1), "Before target: First.")
        source = ["Anna arrives.", "Sie wartet.", "Paul arrives.", "Sie wartet.", "Nobody else."]
        self.assertNotEqual(nearby_context(source, 1), nearby_context(source, 3))

    def test_long_context_is_bounded_while_target_stays_outside_it(self):
        target = "TARGET " * 300
        context = nearby_context(["older " * 2000, target, "following " * 2000], 1)
        self.assertLessEqual(len(context), 1000)
        self.assertNotIn("TARGET", context)
        self.assertIn("…", context)

    def test_distant_document_changes_do_not_change_target_context(self):
        self.assertEqual(nearby_context(["Old opening", "Before", "Target", "After", "Old ending"], 2),
                         nearby_context(["Different opening", "Before", "Target", "After", "Different ending"], 2))

    def test_invalid_target_or_tiny_budget_is_rejected(self):
        with self.assertRaises(IndexError):
            nearby_context([], 0)
        with self.assertRaises(IndexError):
            nearby_context(["Target"], -1)
        with self.assertRaises(ValueError):
            nearby_context(["Target"], 0, 10)


class FocusedAlignmentTests(unittest.TestCase):
    def test_source_group_positions_are_distinct_from_english_word_positions(self):
        draft = SimpleIndexedTranslation.model_validate({"translation": "wants to", "translation_hints": [
            {"word_indices": [0], "hint": "[1:wants to]"}]})
        self.assertEqual(bind_simple_translation("möchte", draft).translation, "wants to")
        draft.translation_hints[0].hint = "[1:wants] [2:to]"
        with self.assertRaisesRegex(ValueError, "SOURCE group"):
            bind_simple_translation("möchte", draft)

    def test_multiword_unit_needs_all_source_positions_and_legacy_text_remains_valid(self):
        draft = SimpleIndexedTranslation.model_validate({"translation": "brings", "translation_hints": [
            {"word_indices": [0, 1], "hint": "[1:brings]"}]})
        with self.assertRaises(ValueError):
            bind_simple_translation("bringt mit", draft)
        draft.translation_hints[0].hint = "[1,2:brings]"
        self.assertEqual(len(bind_simple_translation("bringt mit", draft).translation_hints), 1)
        draft.translation_hints[0].hint = "brings"
        self.assertEqual(bind_simple_translation("bringt mit", draft).translation, "brings")
