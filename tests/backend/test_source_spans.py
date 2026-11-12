"""One source-ID scheme, deterministic marker compilation and strict link checks."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/backend"))
from schemas.quality import SourceAlignedTranslation, source_aligned_schema
from services.hint_validation import bind_source_aligned_translation


def entry(ids, spans):
    return {"word_indices": ids, "english_spans": [{"source_indices": links, "text": text} for links, text in spans]}


def bind(source, hints):
    return bind_source_aligned_translation(source, SourceAlignedTranslation.model_validate({
        "translation": "English translation.", "translation_hints": hints}))


class SourceSpanTests(unittest.TestCase):
    def test_one_source_word_can_map_to_multiple_english_words(self):
        result = bind("möchte", [entry([0], [([0], "would like")])])
        self.assertEqual(result.translation_hints[0].hint, "[1:would like]")
        self.assertEqual(result.translation_hints[0].words, ["möchte"])

    def test_noncontiguous_source_ids_compile_to_local_group_positions(self):
        result = bind("Sie bringt ihm etwas mit.", [entry([0], [([0], "She")]),
            entry([1, 4], [([1, 4], "brings along")]), entry([2], [([2], "him")]),
            entry([3], [([3], "something")])])
        self.assertEqual(result.translation_hints[1].words, ["bringt", "mit"])
        self.assertEqual(result.translation_hints[1].hint, "[1,2:brings along]")

    def test_repeated_words_keep_separate_source_occurrences(self):
        result = bind("sie sieht sie", [entry([2], [([2], "her")]), entry([1], [([1], "sees")]), entry([0], [([0], "she")])])
        self.assertEqual([h.hint for h in result.translation_hints], ["[1:she]", "[1:sees]", "[1:her]"])

    def test_alternatives_can_reference_the_same_source_again(self):
        result = bind("Sie", [entry([0], [([0], "She"), ([], "/"), ([0], "They")])])
        self.assertEqual(result.translation_hints[0].hint, "[1:She] / [1:They]")

    def test_literal_punctuation_is_joined_without_extra_spaces(self):
        result = bind("Siehe da", [entry([0, 1], [([0], "Look"), ([], ","), ([1], "there"), ([], ".")])])
        self.assertEqual(result.translation_hints[0].hint, "[1:Look], [2:there].")

    def test_unknown_cross_group_duplicate_and_missing_links_are_rejected(self):
        good = [entry([0], [([0], "one")]), entry([1], [([1], "two")])]
        for links in [[1], [2], [-1], [0, 0], []]:
            hints = copy.deepcopy(good)
            hints[0]["english_spans"][0]["source_indices"] = links
            with self.assertRaises(ValueError):
                bind("eins zwei", hints)
        with self.assertRaises(ValueError):
            bind("eins zwei", [entry([0, 1], [([1, 0], "one two")])])
        with self.assertRaises(ValueError):
            bind("eins zwei", [entry([0], [([0], "one")])])

    def test_model_cannot_inject_display_markers_or_empty_text(self):
        for text in ["", " ", "[2:wrong]", "[sic]"]:
            with self.assertRaises(ValueError):
                bind("Wort", [entry([0], [([0], text)])])

    def test_wire_schema_bounds_and_strict_source_ids(self):
        schema = source_aligned_schema(["Wort"])
        for bad in [True, "0", .5, -1, 1]:
            with self.assertRaises(ValueError):
                schema.model_validate({"translation": "word", "translation_hints": [entry([0], [([bad], "word")])]})
        good = schema.model_validate({"translation": "word", "translation_hints": [entry([0], [([0], "word")])]})
        self.assertEqual(bind_source_aligned_translation("Wort", good).translation_hints[0].hint, "[1:word]")
