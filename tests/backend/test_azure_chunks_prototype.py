"""Offline contracts for the isolated grammar/Azure experiment."""
import importlib.util
from pathlib import Path
import unittest

import spacy

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/prototype_azure_chunks.py"
spec = importlib.util.spec_from_file_location("azure_chunks", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AzureChunksPrototypeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nlp = spacy.load("de_core_news_sm", disable=["ner"])

    def test_fixed_rules_are_repeatable_and_cover_exact_occurrences(self):
        source = "Die Bank steht neben der Bank."
        first = module.chunk_sentence(self.nlp, source)
        self.assertEqual(first, module.chunk_sentence(self.nlp, source))
        observed = [i for chunk in first["chunks"] for i in chunk["token_ids"]]
        expected = [t.i for t in self.nlp(source) if not t.is_punct and not t.is_space]
        self.assertEqual(sorted(observed), expected)

    def test_separable_verb_groups_without_absorbing_ordinary_object(self):
        packet = module.chunk_sentence(self.nlp, "Sie bringt ihrem Freund morgen ein Buch mit.")
        self.assertIn("bringt … mit", [c["display"] for c in packet["chunks"]])
        self.assertIn("ein Buch", [c["display"] for c in packet["chunks"]])
        self.assertNotIn("bringt ein Buch mit", [c["display"] for c in packet["chunks"]])

    def test_explicit_idiom_preserves_discontinuity(self):
        packet = module.chunk_sentence(self.nlp, "Er steht heute auf dem Schlauch.")
        self.assertIn("steht … auf dem Schlauch", [c["display"] for c in packet["chunks"]])
        self.assertIn("heute", [c["display"] for c in packet["chunks"]])

    def test_noun_phrase_does_not_borrow_the_verb(self):
        packet = module.chunk_sentence(self.nlp, "Sein Chef hatte eine Affäre.")
        self.assertIn("eine Affäre", [c["display"] for c in packet["chunks"]])
        self.assertIn("hatte", [c["display"] for c in packet["chunks"]])

    def test_inclusive_alignment_bounds_and_invalid_links(self):
        self.assertEqual(module.alignment_links("Sie", "She", "0:2-0:2"), [(0, 3, 0, 3)])
        for projection in ["0:3-0:2", "0:2-0:3", "2:1-0:2", "bad"]:
            with self.assertRaises(ValueError):
                module.alignment_links("Sie", "She", projection)

    def test_missing_alignment_is_explicit_not_fabricated(self):
        packet = module.chunk_sentence(self.nlp, "Sie ruft an.")
        result = module.aligned_hints(packet, "She calls.", "")
        self.assertEqual(result["unaligned_source_groups"], len(packet["chunks"]))
        self.assertEqual(result["unmapped_target_words"], ["She", "calls"])
        self.assertTrue(all(g["hint"] is None for g in result["groups"]))

    def test_shared_english_words_merge_source_groups(self):
        packet = {"source": "a b", "chunks": [
            {"token_ids": [0], "source_ranges": [[0, 1]], "text": "a"},
            {"token_ids": [1], "source_ranges": [[2, 3]], "text": "b"}]}
        result = module.aligned_hints(packet, "word", "0:0-0:3 2:2-0:3")
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["token_ids"], [0, 1])
        self.assertEqual(result["groups"][0]["hint"], "word")
        self.assertEqual(result["unmapped_target_words"], [])

    def test_display_marks_only_real_discontinuities(self):
        self.assertEqual(module.merged_source_ranges([[0, 3], [4, 8]], "ein Buch"), [[0, 8]])
        self.assertEqual(module.merged_source_ranges([[0, 6], [12, 15]], "bringt Buch mit"), [[0, 6], [12, 15]])

    def test_astral_offset_contract_is_explicitly_out_of_pilot_scope(self):
        with self.assertRaises(ValueError):
            module.chunk_sentence(self.nlp, "Hallo 😀")

    def test_request_freezes_direct_and_full_sentence_arms_within_budget(self):
        packet = module.prepare([{"id": "simple", "source": "Sie bringt ein Buch mit."}])
        self.assertEqual(packet["params"]["includeAlignment"], "true")
        self.assertEqual(packet["body"][0]["Text"], "Sie bringt ein Buch mit.")
        self.assertGreater(len(packet["body"]), 1)
        self.assertLessEqual(packet["source_characters"], module.CHARACTER_LIMIT)
        self.assertNotIn("context", packet["params"])
