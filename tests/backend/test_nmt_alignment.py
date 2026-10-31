"""Stable source IDs must survive translation; never guess missing alignment."""

import importlib.util
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/prototype_nmt_alignment.py"
spec = importlib.util.spec_from_file_location("nmt_alignment", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class NmtAlignmentTests(unittest.TestCase):
    def test_escaped_unicode_source_round_trip(self):
        cases = [
            {"id": "V01", "source": "ein’ Schäferin & <Sinn>"},
            {"id": "V02", "source": "Durch sie!"},
        ]
        document = module.tagged_document(cases)
        self.assertIn("&amp;", document)
        self.assertIn("&lt;Sinn&gt;", document)
        self.assertEqual(
            module.aligned_segments(document, ["V01", "V02"]),
            [{"id": r["id"], "translation": r["source"]} for r in cases],
        )

    def test_reordered_segments_keep_source_order(self):
        self.assertEqual(
            module.aligned_segments(
                '<div id="V02">Two</div><div id="V01"><i>One</i> &amp; more</div>',
                ["V01", "V02"],
            ),
            [
                {"id": "V01", "translation": "One & more"},
                {"id": "V02", "translation": "Two"},
            ],
        )

    def test_missing_duplicate_unknown_or_unmapped_text_fails(self):
        for document in [
            '<div id="V01">One</div>',
            '<div id="V01">One</div><div id="V01">Again</div>',
            '<div id="V03">Other</div>',
            'Lost text<div id="V01">One</div><div id="V02">Two</div>',
        ]:
            with self.subTest(document=document), self.assertRaises(ValueError):
                module.aligned_segments(document, ["V01", "V02"])

    def test_empty_nested_unclosed_or_unsafe_html_fails(self):
        for document in [
            '<div id="V01"> </div>',
            '<div id="V01"><div id="V01">Nested</div></div>',
            '<div id="V01">Unclosed',
            '<script>x</script><div id="V01">One</div>',
            '<div id="V01"><i>One</div></i>',
        ]:
            with self.subTest(document=document), self.assertRaises(ValueError):
                module.aligned_segments(document, ["V01"])

    def test_source_ids_are_unique_and_nonempty(self):
        for cases in [
            [],
            [{"id": "V01", "source": ""}],
            [{"id": "<bad>", "source": "one"}],
            [{"id": "V01", "source": "one"}, {"id": "V01", "source": "two"}],
        ]:
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                module.tagged_document(cases)
