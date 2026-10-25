"""Exercise installed language pipelines and missing-model diagnostics."""

from __future__ import annotations

import pathlib
import sys
import unittest
from unittest import mock

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

from services import preprocessing_service


class PreprocessingTests(unittest.TestCase):
    """Use real model packages so an incomplete bootstrap fails in CI."""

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
                self.assertEqual(counts, unsplit_counts)

    def test_semicolon_boundaries_do_not_require_whitespace(self):
        service = preprocessing_service.PreprocessingService()
        paragraphs, _ = service.process_text("Der Hund schläft;die Katze wartet;ja.", "German")
        self.assertEqual([s["text"] for s in paragraphs[0]["sentences"]],
                         ["Der Hund schläft;", "die Katze wartet;", "ja."])

    def test_missing_model_reports_setup_command_without_english_fallback(
        self,
    ) -> None:
        service = preprocessing_service.PreprocessingService()
        with mock.patch.object(
            preprocessing_service.spacy, "load", side_effect=OSError("missing")
        ) as load:
            with self.assertRaisesRegex(
                preprocessing_service.MissingLanguageModelError,
                r"de_core_news_sm.*npm run bootstrap",
            ):
                service.process_text("Der Hund läuft.", "German")
        load.assert_called_once_with(
            "de_core_news_sm", disable=["ner", "parser"]
        )


if __name__ == "__main__":
    unittest.main()
