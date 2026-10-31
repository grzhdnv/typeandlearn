"""A span aligner must not silently repair, rewrite, omit or duplicate translations."""

import importlib.util
from pathlib import Path
import unittest

SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts/prototype_nmt_plain_alignment.py"
)
spec = importlib.util.spec_from_file_location("plain_alignment", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PlainAlignmentTests(unittest.TestCase):
    def test_multiline_spans_keep_exact_original_offsets(self):
        text = "  A violet.\n\nIt died:\nYet rejoiced.\n"
        rows = [
            {"id": "V01", "target_span": "A violet."},
            {"id": "V02", "target_span": "It died:\nYet rejoiced."},
        ]
        result = module.validate_spans(text, rows, ["V01", "V02"])
        for r in result:
            self.assertEqual(
                text[r["target_start"] : r["target_end"]], r["translation"]
            )
        self.assertIn("\n", result[1]["translation"])

    def test_rewritten_omitted_reordered_duplicate_or_partial_target_fails(self):
        cases = [
            (
                [
                    {"id": "V01", "target_span": "One!"},
                    {"id": "V02", "target_span": "Two."},
                ],
                ["V01", "V02"],
            ),
            ([{"id": "V01", "target_span": "One."}], ["V01"]),
            (
                [
                    {"id": "V02", "target_span": "Two."},
                    {"id": "V01", "target_span": "One."},
                ],
                ["V01", "V02"],
            ),
            (
                [
                    {"id": "V01", "target_span": "One."},
                    {"id": "V01", "target_span": "Two."},
                ],
                ["V01", "V02"],
            ),
        ]
        for rows, ids in cases:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                module.validate_spans("One. Two.", rows, ids)

    def test_boundary_cannot_cut_word(self):
        with self.assertRaises(ValueError):
            module.validate_spans(
                "Violet",
                [
                    {"id": "V01", "target_span": "Vio"},
                    {"id": "V02", "target_span": "let"},
                ],
                ["V01", "V02"],
            )

    def test_interior_whitespace_is_not_rewritten(self):
        with self.assertRaises(ValueError):
            module.validate_spans(
                "One.\nTwo.", [{"id": "V01", "target_span": "One. Two."}], ["V01"]
            )
