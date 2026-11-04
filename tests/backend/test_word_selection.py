"""Regression cases for canonical vocabulary identity and stable selection."""

import pathlib
import sys
import unittest

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

from models.texts import WordFrequencyRecord
from services.word_selection import collect_forms, filter_word_rows, select_top_words, word_kind


class WordSelectionTests(unittest.TestCase):
    def test_unrecognized_parts_of_speech_are_unclassified_not_other(self) -> None:
        rows = [WordFrequencyRecord(text_id=1,word="unresolved",forms=[{"form":"unresolved","pos":"X","count":1}]),
                WordFrequencyRecord(text_id=1,word="3D",forms=[{"form":"3D","pos":"NUM","count":1}])]
        self.assertEqual(word_kind("X"),"unclassified")
        self.assertEqual(word_kind(""),"unclassified")
        self.assertEqual([row.word for row in filter_word_rows(rows,"unclassified")],["unresolved"])
        self.assertEqual([row.word for row in filter_word_rows(rows,"other")],["3D"])

    def test_form_aggregation_keeps_expansion_evidence_and_source_spelling(self) -> None:
        rows = [WordFrequencyRecord(text_id=tid,word="düster",forms=[{"form":"düst’re","pos":"ADJ","count":1,"analysis_form":"düstere"}]) for tid in (1,2)]
        self.assertEqual(collect_forms(rows),[{"form":"düst’re","pos":"ADJ","count":2,"analysis_form":"düstere"}])

    def test_preserves_case_and_sharp_s_and_merges_only_unicode_equivalents(self) -> None:
        rows = [WordFrequencyRecord(text_id=1, word=word, count=1, translation=definition)
                for word, definition in [("Straße", None), ("Strasse", None),
                                         ("Sie", None), ("sie", None),
                                         ("e\u0301cole", "legacy"), ("école", "canonical")]]
        forward = select_top_words(rows)
        self.assertEqual(forward, select_top_words(list(reversed(rows))))
        self.assertEqual([item.word for item in forward], ["école", "Sie", "Strasse", "Straße", "sie"])
        self.assertEqual(forward[0].count, 2)
        self.assertEqual(forward[0].translation, "canonical")

    def test_blank_definition_does_not_hide_existing_equivalent_definition(self) -> None:
        rows = [WordFrequencyRecord(text_id=1, word="école", translation="  "),
                WordFrequencyRecord(text_id=1, word="e\u0301cole", translation="school")]
        self.assertEqual(select_top_words(rows)[0].translation, "school")
