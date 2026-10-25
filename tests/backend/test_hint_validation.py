"""Meaning-preserving hint normalization and exact source-occurrence coverage."""

import pathlib
import sys
import unittest

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))
from schemas.texts import HintGroup
from services.hint_validation import normalize_hints


class HintValidationTests(unittest.TestCase):
    def hints(self, source, entries):
        return normalize_hints(source, [HintGroup(words=w, hint=h) for w, h in entries])

    def test_punctuation_unicode_apostrophes_and_phrase_entries(self):
        result = self.hints("¿Dónde está l’ora?", [(["Dónde"], "where"), (["está"], "is"), (["l'ora"], "the time")])
        self.assertEqual([g.words for g in result], [["Dónde"], ["está"], ["l'ora"]])
        result = self.hints("l’ora", [(["l'", "ora"], "the time")])
        self.assertEqual(result[0].words, ["l'ora"])
        self.assertEqual(self.hints("e\u0301té!", [(["été"], "summer")])[0].words, ["été"])

    def test_unambiguous_case_is_normalized_but_lemmas_require_repair(self):
        result = self.hints("Ora vedo.", [(["ora"], "Now"), (["vedo"], "I see")])
        self.assertEqual(result[0].words, ["Ora"])
        with self.assertRaises(ValueError):
            self.hints("Ora vedo.", [(["Ora"], "Now"), (["vedere"], "I see")])

    def test_repeated_occurrences_are_preserved(self):
        result = self.hints("Bank Bank.", [(["Bank"], "bench"), (["Bank"], "bank")])
        self.assertEqual([g.hint for g in result], ["bench", "bank"])
        with self.assertRaises(ValueError):
            self.hints("Bank Bank.", [(["Bank"], "bench")])

    def test_missing_extra_empty_and_cross_group_contractions_are_rejected(self):
        cases = [
            ("Hallo Welt.", [(["Hallo"], "hello")]),
            ("Hallo.", [(["Hallo", "Hallo"], "hello")]),
            ("Hallo.", [(["Hallo"], " ")]),
            ("Hallo.", [([], "hello")]),
            ("j'avais su", [(["j'"], "I"), (["avais", "su"], "had known")]),
        ]
        for source, hints in cases:
            with self.subTest(source=source, hints=hints), self.assertRaises(ValueError):
                self.hints(source, hints)

    def test_clause_groups_rejected_without_fabricating_word_meanings(self):
        source = "Die Blumen stehen dicht im Garten."
        for words in [["Die", "Blumen", "stehen", "dicht", "im", "Garten"], [source]]:
            with self.subTest(words=words), self.assertRaisesRegex(ValueError, "minimal meaningful chunks"):
                self.hints(source, [(words, "The flowers stand close in the garden")])

    def test_word_level_meanings_may_use_multiple_english_words(self):
        result = self.hints("Er spielt im Garten.", [
            (["Er"], "he"), (["spielt"], "is playing"),
            (["im"], "in the"), (["Garten"], "garden"),
        ])
        self.assertEqual(result[1].hint, "is playing")
        self.assertEqual(result[2].hint, "in the")

    def test_separable_verb_group_does_not_require_contiguous_words(self):
        result = normalize_hints("Ich stehe früh auf.", [HintGroup(words=["Ich"], hint="I"),
            HintGroup(words=["stehe", "auf"], hint="get up", kind="separable_verb", reason="auf is the separated prefix of aufstehen."),
            HintGroup(words=["früh"], hint="early")])
        self.assertEqual(result[1].words, ["stehe", "auf"])

    def test_longer_minimal_expression_is_allowed_with_justification(self):
        result = normalize_hints("In spite of rain.", [
            HintGroup(words=["In", "spite", "of"], hint="despite", kind="idiom",
                      reason="in spite of is a fixed concessive expression; spite alone suggests malice."),
            HintGroup(words=["rain"], hint="rain"),
        ])
        self.assertEqual(result[0].words, ["In", "spite", "of"])
        self.assertEqual(result[0].kind, "idiom")
        self.assertTrue(result[0].reason)

    def test_unexplained_pairs_and_constructions_require_repair(self):
        for kind, reason in [("word", "Ordinary noun phrase"), ("construction", None), ("idiom", "  ")]:
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "minimal meaningful chunks"):
                normalize_hints("Das Haus.", [HintGroup(words=["Das", "Haus"], hint="the house", kind=kind, reason=reason)])

    def test_source_occurrences_preserve_contractions_hyphens_repeats_and_nfc(self):
        from services.hint_validation import source_tokens
        self.assertEqual(source_tokens("«qu’il» dit-il, qu’il. cafe\u0301"), ["qu'il", "dit-il", "qu'il", "café"])
