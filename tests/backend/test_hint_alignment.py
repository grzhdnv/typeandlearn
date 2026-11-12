from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from pydantic import ValidationError

from services.hint_alignment import HintTokenSpan, alignment_schema, mark_token_spans, plain_hint, token_alignment_schema, validate_alignment


class HintAlignmentTests(unittest.TestCase):
    def test_alternatives_preserve_exact_wording_and_cover_local_positions(self):
        original = "Sie ist es = She is the one / It is she"
        aligned = "Sie ist es = [1:She] [2:is] [3:the one] / [3:It] [2:is] [1:she]"
        validate_alignment(original, aligned, 3)
        self.assertEqual(plain_hint(aligned), original)

    def test_noncontiguous_idiom_is_joint_and_existing_alignment_is_immutable(self):
        validate_alignment("get up", "[1,2:get up]", 2)
        validate_alignment("[1,2:get up]", "[1,2:get up]", 2)
        with self.assertRaises(ValueError):
            validate_alignment("[1,2:get up]", "[1:get up][2:]", 2)

    def test_rejects_wording_punctuation_whitespace_and_position_changes(self):
        for value in ("[1:See] there", "[1:See],  there", "[0:See], there", "[2:See], there", "[1,1:See], there", "See, there"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_alignment("See, there", value, 1)

    def test_schema_rejects_missing_groups_or_missing_source_coverage(self):
        schema = alignment_schema([{"words": ["ruft", "an"], "hint": "calls"}])
        self.assertEqual(schema.model_validate({"hints": ["[1,2:calls]"]}).model_dump(), {"hints": ["[1,2:calls]"]})
        for value in ({"hints": []}, {"hints": ["[1:calls]"]}, {"hints": ["[1,2:phones]"]}):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                schema.model_validate(value)

    def test_numbered_token_insertion_preserves_exact_text_and_alternatives(self):
        value = mark_token_spans("Sie ist es = She is the one / It is she", [
            HintTokenSpan(first=5, last=5, positions=[1]),
            HintTokenSpan(first=6, last=6, positions=[2]),
            HintTokenSpan(first=7, last=8, positions=[3]),
            HintTokenSpan(first=10, last=10, positions=[3]),
            HintTokenSpan(first=11, last=11, positions=[2]),
            HintTokenSpan(first=12, last=12, positions=[1]),
        ], 3)
        self.assertEqual(value, "Sie ist es = [1:She] [2:is] [3:the one] / [3:It] [2:is] [1:she]")

    def test_token_schema_rejects_out_of_bounds_and_overlapping_spans(self):
        schema = token_alignment_schema([{"words": ["ruft", "an"], "hint": "calls by phone"}])
        for spans in ([{"first": 1, "last": 4, "positions": [1, 2]}],
                      [{"first": 1, "last": 3, "positions": [1]}, {"first": 3, "last": 3, "positions": [2]}]):
            with self.subTest(spans=spans), self.assertRaises(ValidationError):
                schema.model_validate({"alignments": [spans]})

    def test_legacy_phrase_word_entries_count_individual_words(self):
        schema = alignment_schema([{"words": ["de la"], "hint": "of the"}])
        schema.model_validate({"hints": ["[1:of] [2:the]"]})


class AlignmentDatabaseVerificationTests(unittest.TestCase):
    def test_database_diff_allows_only_authorized_hint_formatting(self):
        from scripts.align_saved_hints import verify_database

        with tempfile.TemporaryDirectory() as directory:
            old, current = Path(directory) / "old.sqlite", Path(directory) / "current.sqlite"
            for path, hint in ((old, "calls"), (current, "[1,2:calls]")):
                with closing(sqlite3.connect(path)) as connection, connection:
                    connection.execute("CREATE TABLE sentences (id INTEGER PRIMARY KEY, text_id INTEGER, translation_hints TEXT, translation TEXT)")
                    connection.execute("INSERT INTO sentences VALUES (1, 44, ?, 'She calls')", (json.dumps([{"words": ["ruft", "an"], "hint": hint}]),))
                    connection.execute("CREATE TABLE progress (id INTEGER PRIMARY KEY, completed INTEGER)")
                    connection.execute("INSERT INTO progress VALUES (1, 3)")
            self.assertEqual(verify_database(current, old, {44}), {"sentences": 1})
            with self.assertRaises(AssertionError):
                verify_database(current, old, {99})
            with closing(sqlite3.connect(current)) as connection, connection:
                connection.execute("UPDATE progress SET completed=4")
            with self.assertRaisesRegex(AssertionError, "Unexpected changed table"):
                verify_database(current, old, {44})


if __name__ == "__main__":
    unittest.main()
