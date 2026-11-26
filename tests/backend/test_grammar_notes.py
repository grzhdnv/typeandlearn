"""Grammar note persistence, evidence occurrence mapping and safe parser fallback."""
import unittest
from unittest import mock
from schemas.optional_hints import LinkedGroupHints
from schemas.texts import HintGroup
from services.hint_validation import bind_group_hints, normalize_hints
from services.grammar_evidence import grammar_evidence

class GrammarNotesTests(unittest.TestCase):
    def test_note_survives_binding_normalizing_and_json_without_affecting_links(self):
        draft = LinkedGroupHints.model_validate({"translation_hints":[{"word_indices":[0,1,2], "hint":"I'm glad", "mode":"unit", "english_spans":[], "grammar_note":" Reflexive verb: sich freuen. "}]})
        result = bind_group_hints("Ich freue mich.", draft)[0]
        self.assertEqual(result.grammar_note, "Reflexive verb: sich freuen.")
        self.assertEqual(result.hint, "I'm glad")
        self.assertEqual(normalize_hints("Ich freue mich.", [result], require_group_reasons=False)[0].grammar_note, result.grammar_note)
        self.assertEqual(HintGroup.model_validate_json(result.model_dump_json()).grammar_note, result.grammar_note)
        self.assertNotIn("grammar_note", HintGroup(words=["Hund"],hint="dog").model_dump())

    def test_long_or_unclear_source_notes_are_rejected_and_empty_notes_omitted(self):
        base={"word_indices":[0],"hint":"dog","mode":"unit","english_spans":[]}
        with self.assertRaises(ValueError):
            LinkedGroupHints.model_validate({"translation_hints":[{**base,"grammar_note":"x"*181}]})
        value=LinkedGroupHints.model_validate({"translation_hints":[{**base,"grammar_note":"  "}]})
        self.assertIsNone(value.translation_hints[0].grammar_note)
        with self.assertRaises(ValueError):
            LinkedGroupHints.model_validate({"translation_hints":[{**base,"hint":"","source_issue":"Unclear source","grammar_note":"Invented grammar"}]})

    def test_real_german_evidence_maps_repeated_words_to_exact_occurrences(self):
        result=grammar_evidence("Die Katze sieht die Katze.","German")
        self.assertEqual(result["status"],"predicted")
        cats=[t for t in result["tokens"] if t["text"]=="Katze"]
        self.assertEqual([t["source_indices"] for t in cats],[[1],[4]])
        self.assertEqual(cats[0]["lemma"],"Katze")
        self.assertIn("Case",cats[0]["morphology"])
        self.assertNotEqual(cats[0]["dependency"],cats[1]["dependency"])

    def test_missing_parser_other_languages_and_large_evidence_do_not_block_hints(self):
        self.assertEqual(grammar_evidence("Hello","English")["status"],"unavailable")
        self.assertEqual(grammar_evidence("x"*1501,"German")["reason"],"evidence_length_limit")
        with mock.patch("services.grammar_evidence._chunker",side_effect=RuntimeError("private detail")):
            self.assertEqual(grammar_evidence("Hallo","German"),{"status":"unavailable","reason":"parser_unavailable"})

    def test_corrupt_sentence_and_english_contraction_do_not_create_source_grammar_claims(self):
        draft=LinkedGroupHints.model_validate({"translation_hints":[
            {"word_indices":[0],"hint":"","source_issue":"Stray word","mode":"unit","english_spans":[]},
            {"word_indices":[1],"hint":"morning","grammar_note":"Adjective agrees with the noun.","mode":"unit","english_spans":[]}]})
        self.assertTrue(all(h.grammar_note is None for h in bind_group_hints("an morgendlicher",draft)))
        for source,note,expected in [("Es ist","Contraction of es ist.",None),("im","Contraction of in dem.","Contraction of in dem.")]:
            ids=list(range(len(source.split())))
            result=bind_group_hints(source,LinkedGroupHints.model_validate({"translation_hints":[
                {"word_indices":ids,"hint":"it is" if len(ids)>1 else "in the","grammar_note":note,"mode":"unit","english_spans":[]}]}))
            self.assertEqual(result[0].grammar_note,expected)
