"""Occurrence binding protects contractions, repeated forms and public API shape."""
import pathlib
import sys
import unittest

from pydantic import ValidationError

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))
from schemas.quality import source_bound_translation_schema, source_bound_evidence_schema, decode_source_evidence
from services.hint_validation import bind_indexed_translation, source_tokens


class IndexedHintsTests(unittest.TestCase):
    def draft(self, source, groups):
        return source_bound_translation_schema(source_tokens(source)).model_validate({
            "translation": "Meaning", "translation_hints": [
                {"word_indices": indices, "hint": "Meaning", "kind": "construction" if len(indices) > 1 else "word",
                 "reason": "Shared grammatical meaning" if len(indices) > 1 else None} for indices in groups]})

    def test_repeated_occurrences_and_contractions_are_bound_locally(self):
        source = "Mir’s ist's Mir’s."
        result = bind_indexed_translation(source, self.draft(source, [[0], [1], [2]]))
        self.assertEqual([h.words for h in result.translation_hints], [["Mir's"], ["ist's"], ["Mir's"]])
        self.assertEqual([h._source_indices for h in result.translation_hints], [[0], [1], [2]])
        self.assertNotIn("word_indices", result.model_dump_json())
        self.assertNotIn("_source_indices", result.model_dump_json())

    def test_noncontiguous_grammatical_units_retain_their_positions(self):
        source = "Elle ne lui en a donné que deux."
        result = bind_indexed_translation(source, self.draft(source, [[0], [1, 6], [2], [3], [4, 5], [7]]))
        self.assertEqual(result.translation_hints[1].words, ["ne", "que"])
        self.assertEqual(result.translation_hints[1]._source_indices, [1, 6])

    def test_duplicate_and_missing_occurrences_fail_even_with_valid_ids(self):
        for groups in ([[0], [0]], [[0]]):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                bind_indexed_translation("a a", self.draft("a a", groups))

    def test_wire_rejects_objects_coerced_ids_and_out_of_range_indices(self):
        for index in ({"word": "a"}, "0", True, -1, 2):
            with self.subTest(index=index), self.assertRaises(ValidationError):
                self.draft("a b", [[index], [1]])

    def test_source_evidence_has_required_occurrence_keys(self):
        schema = source_bound_evidence_schema(2)
        entry = {"lemma": "a", "role": "subject", "meaning": "a"}
        data = {"source_meaning": "Meaning", "words": {"0": entry, "1": entry},
                "relations": [], "unresolved_references": []}
        evidence = decode_source_evidence(schema.model_validate(data))
        self.assertEqual([w.word_index for w in evidence.words], [0, 1])
        del data["words"]["1"]
        with self.assertRaises(ValidationError):
            schema.model_validate(data)
        data["words"]["2"] = entry
        with self.assertRaises(ValidationError):
            schema.model_validate(data)

    def test_audit_maps_require_every_key_and_bind_relations_locally(self):
        from schemas.quality import source_bound_review_schema, decode_translation_review
        schema = source_bound_review_schema(2, [1], 1)
        meaning = {"english_meaning": "only", "language": "english", "meaning_supported": True}
        data = {"approved": True, "issues": [], "uncertainties": [], "source_meaning": "Meaning",
                "translation_supported": True, "english_hints_supported": True,
                "hint_checks": {"0": meaning, "1": meaning},
                "chunk_checks": {"1": {"judgment": "minimal", "explanation": "Shared restriction"}},
                "relation_checks": {"0": {"meaning_supported": True, "explanation": "Only the given amount"}}}
        decoded = decode_translation_review(schema.model_validate(data), [[0, 1]])
        self.assertEqual(decoded.relation_checks[0].hint_indices, [0, 1])
        self.assertEqual([c.hint_index for c in decoded.hint_checks], [0, 1])
        del data["hint_checks"]["1"]
        with self.assertRaises(ValidationError):
            schema.model_validate(data)

    def test_whitespace_translation_is_not_publishable(self):
        draft = self.draft("a", [[0]])
        draft.translation = "  "
        with self.assertRaises(ValueError):
            bind_indexed_translation("a", draft)

    def test_no_group_or_relation_checks_use_valid_empty_native_arrays(self):
        from schemas.quality import source_bound_review_schema, decode_translation_review
        schema = source_bound_review_schema(1, [], 0)
        output = schema.model_validate({"approved": True, "issues": [], "uncertainties": [],
            "source_meaning": "Hello", "translation_supported": True, "english_hints_supported": True,
            "hint_checks": {"0": {"english_meaning": "Hello", "language": "english", "meaning_supported": True}},
            "chunk_checks": [], "relation_checks": []})
        decoded = decode_translation_review(output, [])
        self.assertEqual(decoded.chunk_checks, [])
        self.assertEqual(decoded.relation_checks, [])
        native = schema.model_json_schema()
        self.assertEqual(native["properties"]["chunk_checks"]["maxItems"], 0)
        self.assertNotIn("ChunkAssessments", native.get("$defs", {}))
