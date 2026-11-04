"""Broad poetry labels for provider metadata, user edits and legacy readback."""
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/backend"))
from core.metadata import normalize_category  # noqa: E402
from schemas.texts import GeneratedMetadata, TextUpdateRequest, TextTitle  # noqa: E402


class CategoryMetadataTests(unittest.TestCase):
    def test_poetic_forms_use_one_broad_category(self):
        for category in ['Ode', 'Poetry (Ode)', 'Poetry / lyric', 'Sonnet', 'Haiku', 'Lyric poetry', 'Elegy', 'Ballad']:
            with self.subTest(category=category):
                self.assertEqual(normalize_category(category), 'Poetry')

    def test_other_categories_and_nulls_are_preserved(self):
        self.assertEqual(normalize_category(' Drama '), 'Drama')
        self.assertEqual(normalize_category('News'), 'News')
        for value in [None, '', 'null', 'undefined']:
            self.assertIsNone(normalize_category(value))

    def test_provider_explicit_edit_and_existing_card_share_the_normalization(self):
        self.assertEqual(GeneratedMetadata(title='Test', difficulty_level='B1', category='Ode').category, 'Poetry')
        self.assertEqual(TextUpdateRequest(category='Poetry (Ode)').category, 'Poetry')
        self.assertEqual(TextTitle(id='1', title='Test', status='processed', category='Ode').category, 'Poetry')
