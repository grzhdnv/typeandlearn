"""Conservative header boundaries preserve source wording and opening verse."""
import pathlib
import sys
import unittest
sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))
from services.intake_headers import local_headers, confirmed_headers, could_have_headers


class IntakeHeadersTests(unittest.TestCase):
    def test_dated_byline_unicode_and_crlf_preserve_exact_body(self):
        body = "Où vont les rêves ?\r\nIls restent ici.\r\n"
        source = "\ufeffLa nuit\r\nÉmile Durand (1800–1870)\r\n\r\n" + body
        result = local_headers(source)
        self.assertEqual((result.title, result.author), ("La nuit", "Émile Durand"))
        self.assertEqual(source[result.body_start:], body)
        self.assertTrue(source.startswith("\ufeffLa nuit"))

    def test_explicit_labels_accept_author_first_and_keep_body_repetitions(self):
        source = "Author: Maria Rossi\nTitle: La sera\n\nMaria Rossi canta La sera."
        result = local_headers(source)
        self.assertEqual((result.title, result.author), ("La sera", "Maria Rossi"))
        self.assertEqual(source[result.body_start:], "Maria Rossi canta La sera.")

    def test_undated_byline_and_user_supplied_pair(self):
        for author in ["By Anna Keller", "Anna Keller"]:
            source = f"Der Garten\n{author}\n\nDer Hund schläft."
            result = local_headers(source, "Der Garten", "Anna Keller")
            self.assertEqual(source[result.body_start:], "Der Hund schläft.")

    def test_inferred_title_alone_requires_positive_header_claim(self):
        source = "Canto della sera\n\nAdagio\nIl cielo è chiaro."
        self.assertEqual(local_headers(source).body_start, 0)
        self.assertTrue(could_have_headers(source))
        self.assertEqual(confirmed_headers(source, "Canto della sera", None, []).body_start, 0)
        result = confirmed_headers(source, "Canto della sera", None, ["Canto della sera"])
        self.assertEqual(source[result.body_start:], "Adagio\nIl cielo è chiaro.")

    def test_nonleading_invented_or_body_lines_cannot_be_removed(self):
        source = "Le jardin\n\nLe chat dort.\nLe jardin est beau."
        for proposed in [["Un autre titre"], ["Le chat dort."], ["Le jardin", "Le chat dort."],
                         ["Le jardin", "Le jardin"]]:
            with self.subTest(proposed=proposed):
                self.assertEqual(confirmed_headers(source, "Le jardin", None, proposed).body_start, 0)

    def test_opening_verse_and_narrative_are_preserved_without_header_evidence(self):
        for source in ["Silent night\nThe stars are bright.\n\nWe sing together.",
                       "By the river\n\nThe birds are singing.",
                       "Der Hund läuft.\n\nDie Sonne scheint."]:
            self.assertEqual(local_headers(source).body_start, 0)
        self.assertFalse(could_have_headers("Der Hund läuft.\n\nDie Sonne scheint."))

    def test_metadata_only_or_empty_remainder_never_becomes_empty_practice(self):
        for source in ["Title: Evening", "Evening\nAnna Keller (1800–1870)\n\n",
                       "Title: Evening\nAuthor: Anna Keller\n\n1234"]:
            self.assertEqual(local_headers(source).body_start, 0)
        self.assertEqual(confirmed_headers("Evening", "Evening", None, ["Evening"]).body_start, 0)

    def test_decomposed_author_and_dates_are_recognized_without_normalizing_body(self):
        source = "La nuit\nE\u0301mile Durand (1800—1870)\n\nLe ciel est e\u0301toile\u0301."
        result = local_headers(source)
        self.assertEqual(source[result.body_start:], "Le ciel est e\u0301toile\u0301.")
