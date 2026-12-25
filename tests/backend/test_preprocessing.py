"""Exercise installed language pipelines and missing-model diagnostics."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import pathlib
import sys
import unittest
from unittest import mock

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

from services import preprocessing_service


class PreprocessingTests(unittest.TestCase):
    """Use real model packages so an incomplete bootstrap fails in CI."""

    def test_language_cache_evicts_least_recent_and_reloads_identical_output(self):
        service = preprocessing_service.PreprocessingService()
        text = "Eine düst’re Wolke zieht vorbei;der Hund läuft."
        before = service.process_text(text, "German")
        german = service._get_nlp("German")
        english = service._get_nlp("English")
        self.assertIs(service._get_nlp("GERMAN"), german)
        service._get_nlp("Spanish")
        self.assertIs(service._get_nlp("German"), german)
        self.assertIsNot(service._get_nlp("English"), english)
        service._get_nlp("Italian")
        self.assertEqual(len(service._models), 2)
        self.assertEqual(service.process_text(text, "German"), before)
        self.assertIsNot(service._get_nlp("German"), german)
        self.assertEqual([s["text"] for s in before[0][0]["sentences"]],
                         ["Eine düst’re Wolke zieht vorbei;", "der Hund läuft."])

    def test_concurrent_cold_load_publishes_one_complete_pipeline(self):
        service = preprocessing_service.PreprocessingService()
        with ThreadPoolExecutor(max_workers=4) as pool:
            pipelines = list(pool.map(service._get_nlp, ["English"] * 4))
        self.assertTrue(all(p is pipelines[0] for p in pipelines))
        self.assertIn("sentencizer", pipelines[0].pipe_names)
        self.assertFalse({"ner", "parser"}.intersection(pipelines[0].component_names))

    def test_german_grammar_and_alignment_share_one_parser(self):
        from services import german_chunks
        import spacy

        german_chunks._parser.cache_clear()
        self.addCleanup(german_chunks._parser.cache_clear)
        with mock.patch("spacy.load", wraps=spacy.load) as load:
            german_chunks.GermanChunker().parse("Die Katze schläft.")
            result = german_chunks.GermanChunker().grammar_evidence("Der Hund läuft.")
        self.assertEqual(result["status"], "predicted")
        load.assert_called_once_with("de_core_news_sm", exclude=["ner"])

    def test_supported_language_pipelines(self) -> None:
        samples = (
            ("German", "Der kleine Hund läuft im Garten. Die Sonne scheint.",
             "Hund"),
            ("French", "Le petit chat dort dans le jardin. Le soleil brille.",
             "chat"),
            ("Italian", "Il piccolo gatto dorme in giardino. Il sole splende.",
             "gatto"),
            ("Spanish", "El pequeño gato duerme en el jardín. El sol brilla.",
             "gato"),
            ("English", "The small cat sleeps in the garden. The sun shines.",
             "cat"),
        )
        service = preprocessing_service.PreprocessingService()
        for language, text, expected_word in samples:
            with self.subTest(language=language):
                paragraphs, frequencies = service.process_text(text, language)
                self.assertEqual(len(paragraphs), 1)
                sentences = paragraphs[0]["sentences"]
                self.assertEqual(len(sentences), 2)
                self.assertEqual(" ".join(s["text"] for s in sentences), text)
                self.assertIn(expected_word, [f["word"] for f in frequencies])

    def test_internal_german_elisions_preserve_source_and_recover_adjectives(self):
        service = preprocessing_service.PreprocessingService()
        source = "Eine düst’re Wolke mir. Eine düst're Wolke mir. Eine düstʼre Wolke mir."
        paragraphs, words = service.process_text(source,"German")
        entry = next(word for word in words if word["word"]=="düster")
        self.assertEqual(entry["count"],3)
        self.assertEqual({form["form"] for form in entry["forms"]},{"düst’re","düst're","düstʼre"})
        self.assertTrue(all(form["pos"]=="ADJ" and form["analysis_form"]=="düstere" for form in entry["forms"]))
        self.assertEqual(sum(word["count"] for word in words),12)
        self.assertFalse({"düst","Re","re"} & {word["word"] for word in words})
        self.assertEqual(" ".join(sentence["text"] for sentence in paragraphs[0]["sentences"]),source)
        for source, lemma, expanded in [("Eine finst're Nacht.","finster","finstere"),
                                        ("Eine dunk’le Nacht.","dunkel","dunkele")]:
            with self.subTest(source=source):
                entry = next(word for word in service.process_text(source,"German")[1] if word["word"]==lemma)
                self.assertEqual(entry["forms"][0]["analysis_form"],expanded)

    def test_unsupported_elisions_are_intact_without_invented_expansions(self):
        service = preprocessing_service.PreprocessingService()
        _, words = service.process_text("Eine heil’ge Stätte. Eine foo’re Wolke. Eine foo’bar Wolke. Eine foo’bar’baz Wolke.","German")
        entries = {word["word"]:word for word in words}
        for source in ("heil’ge","foo’re","foo’bar","foo’bar’baz"):
            self.assertIn(source,entries)
            self.assertEqual(entries[source]["forms"],[{"form":source,"pos":"X","count":1}])
        self.assertNotIn("heileg",entries)
        self.assertNotIn("fooer",entries)

    def test_contractions_and_quotation_boundaries_keep_language_tokenizer_analysis(self):
        from services.vocabulary_tokens import vocabulary_tokens
        service = preprocessing_service.PreprocessingService()
        samples = [("German","Ich hab’s gesehen. 'Hallo' sagte er. Er kommt ’ morgen."),
                   ("English","I don't know O’Neill. She said 'hello'."),
                   ("French","L’amour et l’amitié sont précieux."),
                   ("Italian","L’amore è nell’aria.")]
        for language, source in samples:
            with self.subTest(language=language):
                nlp = service._get_nlp(language)
                doc = nlp(source)
                expected = [(token.text,token.lemma_.strip() or token.text,token.pos_ or "X")
                            for token in doc if not token.is_punct and not token.is_space
                            and any(char.isalpha() for char in token.text)]
                actual = [(token.form,token.lemma,token.pos) for token in vocabulary_tokens(doc,nlp,language)]
                self.assertEqual(actual,expected)

    def test_all_word_types_and_source_forms_are_retained_without_raw_candidate_cap(self):
        service = preprocessing_service.PreprocessingService()
        source = "The cats are in the garden and they do not sleep. " + " ".join(f"word{index}" for index in range(70))
        _, words = service.process_text(source,"English","llm")
        forms = [form for word in words for form in word["forms"]]
        original = {form["form"] for form in forms}
        self.assertTrue({"The","cats","are","in","the","and","they","do","not"} <= original)
        self.assertGreater(len(words),50)
        self.assertEqual(sum(word["count"] for word in words),81)
        self.assertEqual(sum(form["count"] for form in forms),81)
        cats = next(word for word in words if word["word"]=="cat")
        self.assertIn({"form":"cats","pos":"NOUN","count":1},cats["forms"])
        self.assertEqual(words,service.process_text(source,"English","spacy")[1])

    def test_semicolons_break_sentences_even_before_lowercase_or_short_clauses(self):
        service = preprocessing_service.PreprocessingService()
        for language, source in [
            ("German", "Ein Veilchen stand; es war klein; ja. Dann ging sie."),
            ("Italian", "Ti cercai; non eri qui; sì. Poi partii."),
            ("French", "Il attend; elle arrive; oui. Ils partent."),
        ]:
            with self.subTest(language=language):
                paragraphs, counts = service.process_text(source, language, filtering_method="llm")
                sentences = [s["text"] for s in paragraphs[0]["sentences"]]
                self.assertEqual(len(sentences), 4)
                self.assertTrue(sentences[0].endswith(";"))
                self.assertTrue(sentences[1].endswith(";"))
                self.assertEqual(" ".join(sentences), source)
                _, unsplit_counts = service.process_text(source.replace(";", ","), language, filtering_method="llm")
                def source_counts(frequencies):
                    result = Counter()
                    for word in frequencies:
                        for form in word["forms"]:
                            result[form["form"]] += form["count"]
                    return result
                # Sentence punctuation can change the local model's POS/lemma
                # predictions; it must never change retained source occurrences.
                self.assertEqual(source_counts(counts), source_counts(unsplit_counts))

    def test_semicolon_boundaries_do_not_require_whitespace(self):
        service = preprocessing_service.PreprocessingService()
        paragraphs, _ = service.process_text("Der Hund schläft;die Katze wartet;ja.", "German")
        self.assertEqual([s["text"] for s in paragraphs[0]["sentences"]],
                         ["Der Hund schläft;", "die Katze wartet;", "ja."])

    def test_missing_model_reports_setup_command_without_english_fallback(
        self,
    ) -> None:
        service = preprocessing_service.PreprocessingService()
        with mock.patch(
            "spacy.load", side_effect=OSError("missing")
        ) as load:
            with self.assertRaisesRegex(
                preprocessing_service.MissingLanguageModelError,
                r"de_core_news_sm.*npm run bootstrap",
            ):
                service.process_text("Der Hund läuft.", "German")
        load.assert_called_once_with(
            "de_core_news_sm", exclude=["ner", "parser"]
        )


if __name__ == "__main__":
    unittest.main()
