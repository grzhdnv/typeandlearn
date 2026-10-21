import sys
import unittest
from pathlib import Path
from sqlmodel import SQLModel, create_engine

# Add apps/backend to Python path so we can import modules directly
backend_dir = Path(__file__).resolve().parents[2] / "apps" / "backend"
sys.path.append(str(backend_dir))

# Import directly (not via apps.backend) to prevent double-importing in SQLModel metadata registry
from models.texts import SentenceRecord, TextRecord, WordFrequencyRecord
from repositories.text_repository import TextRepository


class TextRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        """Set up an isolated in-memory SQLite database for each test."""
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}
        )
        SQLModel.metadata.create_all(self.engine)
        self.repository = TextRepository(self.engine)
        self.owner = "user_alpha"
        self.other_owner = "user_beta"

    def tearDown(self) -> None:
        """Dispose of the database engine to close connections."""
        self.engine.dispose()

    def test_save_and_load_roundtrip(self) -> None:
        """Verify that records are successfully written to and read from the database."""
        record = TextRecord(
            owner_id=self.owner,
            title="Sample Text",
        )

        saved = self.repository.save_text(record)
        self.assertIsNotNone(saved.id)
        self.assertEqual(saved.title, "Sample Text")
        self.assertEqual(saved.owner_id, self.owner)

        loaded = self.repository.load_all_texts(self.owner)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].title, "Sample Text")
        self.assertEqual(loaded[0].id, saved.id)

    def test_delete_text_removes_dependent_sentences(self) -> None:
        """Verify deleting a text removes its sentences instead of orphaning them."""
        record = self.repository.save_text(
            TextRecord(owner_id=self.owner, title="Cascade Check")
        )
        assert record.id is not None
        self.repository.save_sentences([
            SentenceRecord(
                owner_id=self.owner,
                text_id=record.id,
                paragraph_index=0,
                sentence_index=0,
                original_text="Guten Tag.",
                translation="Good day.",
            )
        ])

        self.repository.delete_text(record.id, self.owner)

        self.assertIsNone(self.repository.load_one_text(record.id, self.owner))
        self.assertEqual(self.repository.load_sentences(record.id, self.owner), [])

    def test_load_one(self) -> None:
        """Verify loading a single text record by its database ID and owner."""
        record = TextRecord(
            owner_id=self.owner,
            title="Another Text",
        )
        saved = self.repository.save_text(record)
        assert saved.id is not None

        loaded = self.repository.load_one_text(saved.id, self.owner)
        assert loaded is not None
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.title, "Another Text")

        # Wrong owner cannot access
        wrong_owner_loaded = self.repository.load_one_text(saved.id, self.other_owner)
        self.assertIsNone(wrong_owner_loaded)

        non_existent = self.repository.load_one_text(999, self.owner)
        self.assertIsNone(non_existent)

    def test_load_titles(self) -> None:
        """Verify loading lightweight metadata works correctly and scopes by owner."""
        r1 = TextRecord(owner_id=self.owner, title="Text One")
        r2 = TextRecord(owner_id=self.owner, title="Text Two")
        r_other = TextRecord(owner_id=self.other_owner, title="Other Text")
        self.repository.save_text(r1)
        self.repository.save_text(r2)
        self.repository.save_text(r_other)

        titles = self.repository.load_titles(self.owner)
        self.assertEqual(len(titles), 2)
        self.assertEqual(titles[0].title, "Text One")
        self.assertEqual(titles[1].title, "Text Two")

        other_titles = self.repository.load_titles(self.other_owner)
        self.assertEqual(len(other_titles), 1)
        self.assertEqual(other_titles[0].title, "Other Text")

    def test_language_totals_scope_owner_language_and_selected_word_forms(self) -> None:
        def seed(owner, language, words):
            record = self.repository.save_text(TextRecord(owner_id=owner, title="Synthetic", language=language))
            assert record.id is not None
            self.repository.save_word_frequencies([
                WordFrequencyRecord(owner_id=owner, text_id=record.id, word=word, count=count)
                for word, count in words
            ])
            return record.id
        current = seed(self.owner, "German", [("Hund", 2), ("Maße", 3), ("Masse", 4)])
        other = seed(self.owner, " german ", [("Hund", 5), ("Maße", 1), ("Masse", 7)])
        seed(self.owner, "French", [("Hund", 99)])
        foreign = seed(self.other_owner, "German", [("Hund", 999)])
        # Even malformed legacy rows cannot cross the parent/word ownership join.
        self.repository.save_word_frequencies([
            WordFrequencyRecord(owner_id=self.owner, text_id=foreign, word="Hund", count=9999)
        ])
        self.assertEqual(self.repository.load_language_word_counts(self.owner, "GERMAN", ["Hund", "Maße", "Masse"]),
                         {"Hund": 7, "Maße": 4, "Masse": 11})
        self.assertEqual(self.repository.load_language_word_counts(self.owner, "German", []), {})
        self.repository.delete_text(other, self.owner)
        self.assertEqual(self.repository.load_language_word_counts(self.owner, "German", ["Hund"]), {"Hund": 2})
        self.repository.delete_text(current, self.owner)
        self.assertEqual(self.repository.load_language_word_counts(self.owner, "German", ["Hund"]), {})

    def test_language_totals_include_lower_ranked_and_unicode_equivalent_words(self) -> None:
        record = self.repository.save_text(TextRecord(owner_id=self.owner, title="Synthetic", language="French"))
        assert record.id is not None
        self.repository.save_word_frequencies([
            WordFrequencyRecord(owner_id=self.owner, text_id=record.id, word=f"word-{index}", count=10)
            for index in range(20)
        ] + [
            WordFrequencyRecord(owner_id=self.owner, text_id=record.id, word="école", count=2),
            WordFrequencyRecord(owner_id=self.owner, text_id=record.id, word="e\u0301cole", count=3),
        ])
        self.assertEqual(self.repository.load_language_word_counts(self.owner, "French", ["école"]), {"école": 5})

    def test_delete(self) -> None:
        """Verify deleting records by ID and owner removes them cleanly."""
        record = TextRecord(owner_id=self.owner, title="To Delete")
        saved = self.repository.save_text(record)
        assert saved.id is not None

        # Other owner attempting delete returns None and does not delete
        cross_deleted = self.repository.delete_text(saved.id, self.other_owner)
        self.assertIsNone(cross_deleted)
        self.assertEqual(len(self.repository.load_all_texts(self.owner)), 1)

        deleted = self.repository.delete_text(saved.id, self.owner)
        assert deleted is not None
        self.assertIsNotNone(deleted)
        self.assertEqual(deleted.title, "To Delete")

        loaded = self.repository.load_all_texts(self.owner)
        self.assertEqual(len(loaded), 0)

        # Deleting a non-existent ID should return None and not raise an error
        deleted_none = self.repository.delete_text(999, self.owner)
        self.assertIsNone(deleted_none)


if __name__ == "__main__":
    unittest.main()
