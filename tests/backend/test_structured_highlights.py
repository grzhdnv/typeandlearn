"""Exact links, whole meanings, replay and manual-edit preservation on saved annotations."""
from copy import deepcopy
from typing import cast
import unittest
from unittest import mock

from pydantic import ValidationError
from sqlalchemy import Engine
import test_text_api as fixtures

from repositories.text_repository import TextRepository
from schemas.optional_hints import LinkedGroupHints
from schemas.texts import HintGroup, HintAlignment, HintLink, SentenceTranslation
from services.azure_alignment import make_hints
from services.german_chunks import GermanChunker
from services.hint_validation import bind_group_hints, normalize_hints


def linked(source_ids, hint, links):
    return HintGroup(words=["word"] * len(source_ids), hint=hint, source_indices=source_ids,
        alignment=HintAlignment(mode="links", links=[HintLink(source_indices=ids, target_ranges=ranges) for ids, ranges in links]))


class StructuredHighlightTests(unittest.TestCase):
    def test_reordered_and_discontinuous_llm_segments_keep_exact_text_and_global_ids(self):
        draft = LinkedGroupHints.model_validate({"translation_hints": [{"word_indices": [0, 1, 2],
            "hint": "She is the one / It is she", "mode": "links", "english_spans": [
                {"text": "She", "word_indices": [0]}, {"text": " is ", "word_indices": [1]},
                {"text": "the one", "word_indices": [2]}, {"text": " / ", "word_indices": []},
                {"text": "It", "word_indices": [2]}, {"text": " is ", "word_indices": [1]},
                {"text": "she", "word_indices": [0]}]}]})
        result = bind_group_hints("Sie ist es.", draft)[0]
        self.assertEqual(result.source_indices, [0, 1, 2])
        assert result.alignment is not None
        self.assertEqual(result.hint, "She is the one / It is she")
        self.assertEqual([result.hint[a:b] for link in result.alignment.links if link.source_indices == [0] for a, b in link.target_ranges], ["She", "she"])
        self.assertEqual(HintGroup.model_validate_json(result.model_dump_json()).model_dump(), result.model_dump())

    def test_omitted_separators_bind_to_exact_saved_gloss(self):
        groups = [{"word_indices": [0, 1], "mode": "links", "hint": "this pressure",
                   "english_spans": [{"word_indices": [0], "text": "this"}, {"word_indices": [1], "text": "pressure"}]}]
        hint = bind_group_hints("diesen Druck", LinkedGroupHints.model_validate({"translation_hints": groups}))[0]
        assert hint.alignment
        self.assertEqual([link.target_ranges for link in hint.alignment.links], [[(0, 4)], [(5, 13)]])

    def test_single_owner_receives_whole_saved_gloss_with_alternatives(self):
        groups = [{"word_indices": [0], "hint": "releasing / letting go", "mode": "links",
                   "english_spans": [{"word_indices": [0], "text": "releasing"}]}]
        hint = bind_group_hints("entlassend", LinkedGroupHints.model_validate({"translation_hints": groups}))[0]
        assert hint.alignment
        self.assertEqual(hint.alignment.links[0].target_ranges, [(0, len(hint.hint))])

    def test_wire_segments_reject_changed_wording_ids_and_unsignaled_whole_units(self):
        baseline = {"translation_hints": [{"word_indices": [0, 1], "hint": "calls", "mode": "links",
            "english_spans": [{"text": "calls", "word_indices": [0, 1]}]}]}
        for change in [lambda g: g.update(hint="phones"), lambda g: g["english_spans"][0].update(word_indices=[2]),
                       lambda g: g["english_spans"][0].update(word_indices=[0, 0]), lambda g: g.update(mode="unit")]:
            payload = deepcopy(baseline)
            change(payload["translation_hints"][0])
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                bind_group_hints("ruft an.", LinkedGroupHints.model_validate(payload))

    def test_semantic_generation_requires_a_shared_unit_instead_of_dropping_members(self):
        result = bind_group_hints("auf dem Schlauch", LinkedGroupHints.model_validate({"translation_hints": [
            {"word_indices": [0, 1, 2], "hint": "is stumped", "mode": "unit", "english_spans": []}]}))[0]
        assert result.alignment is not None
        self.assertEqual(result.alignment.mode, "unit")
        with self.assertRaisesRegex(ValueError, "Every source member"):
            bind_group_hints("auf dem Schlauch", LinkedGroupHints.model_validate({"translation_hints": [
                {"word_indices": [0, 1, 2], "hint": "is stumped", "mode": "links",
                 "english_spans": [{"text": "is stumped", "word_indices": []}]}]}))

    def test_semantic_generation_rejects_split_contractions_and_fragment_glosses(self):
        for meaning in ["m glad", "'re listening", "’m happy"]:
            with self.subTest(meaning=meaning), self.assertRaisesRegex(ValueError, "contraction fragment"):
                bind_group_hints("freue", LinkedGroupHints.model_validate({"translation_hints": [
                    {"word_indices": [0], "hint": meaning, "mode": "unit", "english_spans": []}]}))
        with self.assertRaisesRegex(ValueError, "contraction"):
            bind_group_hints("Es ist", LinkedGroupHints.model_validate({"translation_hints": [
                {"word_indices": [0, 1], "hint": "It's", "mode": "links", "english_spans": [
                    {"text": "It", "word_indices": [0]}, {"text": "'s", "word_indices": [1]}]}]}))

    def test_schema_rejects_bad_offsets_duplicate_ids_and_foreign_groups(self):
        for ids, ranges in [([1], [(0, 4)]), ([0, 0], [(0, 4)]), ([0], [(-1, 4)]),
                            ([0], [(0, 9)]), ([0], [(2, 2)]), ([0], [(0, 4), (0, 4)]), ([0], [(0.5, 4)])]:
            with self.subTest(ids=ids, ranges=ranges), self.assertRaises(ValidationError):
                linked([0], "word", [(ids, ranges)])
        with self.assertRaises(ValidationError):
            HintGroup(words=["word"], hint="word", alignment=HintAlignment(mode="unit"))

    def test_unicode_offsets_count_codepoints_and_preserve_decomposed_spelling(self):
        draft = LinkedGroupHints.model_validate({"translation_hints": [{"word_indices": [0], "hint": "😀 cafe\u0301",
            "mode": "links", "english_spans": [{"text": "😀 ", "word_indices": []}, {"text": "cafe\u0301", "word_indices": [0]}]}]})
        result = bind_group_hints("Café", draft)[0]
        assert result.alignment is not None
        self.assertEqual(result.alignment.links[0].target_ranges, [(2, 7)])
        self.assertEqual(result.hint, "😀 cafe\u0301")

    def test_normalization_retains_links_and_checks_occurrence_identity(self):
        hint = HintGroup(words=["Bank"], hint="bench", source_indices=[1],
            alignment=HintAlignment(mode="links", links=[HintLink(source_indices=[1], target_ranges=[(0, 5)])]))
        other = HintGroup(words=["Bank"], hint="bank", source_indices=[0])
        result = normalize_hints("Bank Bank.", [other, hint], require_group_reasons=False)
        self.assertEqual(result[1].alignment, hint.alignment)
        with self.assertRaises(ValueError):
            normalize_hints("Bank Baum.", [other, hint], require_group_reasons=False)

    def test_azure_noun_phrase_keeps_fine_word_links_inside_the_existing_group(self):
        source, target = "Der große Hund läuft.", "The big dog runs."
        packet = {"source": source, "parse": [{"lemma": w} for w in ["der", "groß", "Hund", "laufen"]],
            "chunks": [{"token_ids": [0, 1, 2], "source_ranges": [[0, 3], [4, 9], [10, 14]]},
                       {"token_ids": [3], "source_ranges": [[15, 20]]}]}
        hints, mode = make_hints(packet, target, "0:2-0:2 4:8-4:6 10:13-8:10 15:19-12:15")
        self.assertEqual(mode, "aligned")
        noun = hints[0]
        self.assertEqual(noun.hint, "The big dog")
        assert noun.alignment is not None
        self.assertEqual([(link.source_indices, [noun.hint[a:b] for a, b in link.target_ranges]) for link in noun.alignment.links],
            [([0], ["The"]), ([1], ["big"]), ([2], ["dog"])])

    def test_azure_joint_particle_is_distinct_from_the_identical_preposition(self):
        source, target = "Er ruft an der Tür an.", "He calls at the door."
        packet = GermanChunker().parse(source)
        hints, _ = make_hints(packet, target, "0:1-0:1 3:6-3:7 8:9-9:10 11:13-12:14 15:17-16:19")
        verb = next(h for h in hints if h.source_indices == [1, 5])
        assert verb.alignment is not None
        self.assertEqual(verb.kind, "separable_verb")
        self.assertTrue(all(link.source_indices == [1, 5] for link in verb.alignment.links))
        self.assertTrue(all(2 not in link.source_indices for link in verb.alignment.links))

    def test_azure_recognized_idiom_retains_a_whole_meaning(self):
        packet = GermanChunker().parse("Er steht auf dem Schlauch.")
        hints, _ = make_hints(packet, "He is stumped.", "0:1-0:1 3:7-3:12 9:23-3:12")
        idiom = next(h for h in hints if h.kind == "idiom")
        assert idiom.alignment is not None
        self.assertEqual(idiom.alignment.mode, "unit")
        self.assertEqual(idiom.alignment.links, [])


class SavedHighlightTests(unittest.TestCase):
    engine: Engine
    llm: mock.Mock
    client: fixtures.testclient.TestClient
    worker: fixtures.Worker
    job_repo: fixtures.job_repository.JobRepository

    def setUp(self):
        fixtures.TextApiTests.setUp(cast(fixtures.TextApiTests, self))
        self.repo = TextRepository(self.engine)
        self.hint = HintGroup(words=["Der", "Hund", "läuft"], hint="The dog runs", source_indices=[0, 1, 2], grammar_note="Present tense: laufen.",
            alignment=HintAlignment(mode="links", links=[HintLink(source_indices=[0], target_ranges=[(0, 3)]),
                HintLink(source_indices=[1], target_ranges=[(4, 7)]), HintLink(source_indices=[2], target_ranges=[(8, 12)])]))
        self.llm.translate_text_async.return_value = SentenceTranslation(translation="The dog runs.", translation_hints=[self.hint])
        result = self.client.post("/texts", json={"text": "Der Hund läuft.", "language": "German"})
        self.ident = result.json()["id"]
        self.worker.process_one_job()

    def data(self):
        return self.client.get(f"/texts/{self.ident}").json()["data"]

    def edit(self, **overrides):
        return self.client.patch(f"/texts/{self.ident}/annotations", json={"target_type": "original", "sentence_index": 0,
            "source": "Der Hund läuft.", "expected_translation": "The dog runs.", "expected_hints": ["The dog runs"],
            "translation": "The dog runs.", "hints": ["The dog runs"], **overrides})

    def test_saved_links_survive_readback_without_changing_source_progress_or_translation(self):
        self.client.post(f"/texts/{self.ident}/progress", json={"sentence_index": 0})
        data = self.data()
        hint = data["original_paragraphs"][0]["sentences"][0]["translation_hints"][0]
        self.assertEqual(HintGroup.model_validate(hint).alignment, self.hint.alignment)
        self.assertEqual(data["source_text"], "Der Hund läuft.")
        self.assertEqual(data["completed_sentence_indices"], [0])
        self.assertEqual(data["original_paragraphs"][0]["sentences"][0]["translation"], "The dog runs.")

    def test_hint_text_edit_drops_stale_links_and_protects_the_manual_result(self):
        self.assertEqual(self.edit(hints=["[1:The] [2:dog] [3:runs]"]).status_code, 200)
        row = self.repo.load_sentences(self.ident, "owner_local_default")[0]
        self.assertNotIn("alignment", (row.translation_hints or [])[0])
        self.assertNotIn("grammar_note", (row.translation_hints or [])[0])
        self.assertFalse(self.repo._rebuildable_hints(row))
        self.assertEqual((row.alignment_metadata or {})["review_reason"], "manual_edit")
        self.assertEqual(self.data()["original_paragraphs"][0]["sentences"][0]["translation_hints"][0]["hint"], "[1:The] [2:dog] [3:runs]")

    def test_noop_edit_preserves_exact_links_but_translation_edit_invalidates_them(self):
        self.assertEqual(self.edit().status_code, 200)
        self.assertIn("alignment", (self.repo.load_sentences(self.ident, "owner_local_default")[0].translation_hints or [])[0])
        self.assertEqual((self.repo.load_sentences(self.ident, "owner_local_default")[0].translation_hints or [])[0]["grammar_note"], "Present tense: laufen.")
        self.assertEqual(self.edit(translation="The dog is running.").status_code, 200)
        self.assertNotIn("alignment", (self.repo.load_sentences(self.ident, "owner_local_default")[0].translation_hints or [])[0])
        self.assertNotIn("grammar_note", (self.repo.load_sentences(self.ident, "owner_local_default")[0].translation_hints or [])[0])

    def test_explicit_refresh_of_known_automatic_evidence_compares_the_full_old_annotations(self):
        row = self.repo.load_sentences(self.ident, "owner_local_default")[0]
        row.translation_hints = [{"words": ["Der", "Hund", "läuft"], "hint": "The dog runs", "source_indices": [0, 1, 2]}]
        row.alignment_metadata = {"mode": "aligned", "derivation_version": "old-automatic"}
        self.repo.update_sentence(row)
        self.repo.queue_hints(self.ident, row.owner_id, target_type="original", sentence_index=0, retry=True)
        job = next(j for j in reversed(self.job_repo.load_jobs_by_text(self.ident, row.owner_id)) if j.task_type == "practice_hints")
        self.assertTrue(job.payload["rebuild"])
        self.assertEqual(self.data()["original_paragraphs"][0]["sentences"][0]["hint_status"], "queued")
        self.assertTrue(self.repo.save_hints(self.ident, row.owner_id, job.payload, row.original_text, row.translation or "", [self.hint]))
        self.assertFalse(self.repo.save_hints(self.ident, row.owner_id, job.payload, row.original_text, row.translation or "", [self.hint]))
