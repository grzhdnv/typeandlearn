"""Corrections persist through the API without changing source, grouping or progress."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, create_engine, select

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/backend"))
import app  # noqa: E402
from api.routes import texts  # noqa: E402
from core.auth import get_current_owner_id  # noqa: E402
from models.texts import TextRecord, SentenceRecord, PracticeSentenceRecord  # noqa: E402
from repositories.text_repository import TextRepository  # noqa: E402
from services.text_service import TextService  # noqa: E402


class AnnotationEditTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"EMBEDDED_WORKER_ENABLED": "false"}))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(
            f"sqlite:///{directory}/edits.sqlite",
            connect_args={"check_same_thread": False},
        )
        SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.repo = TextRepository(self.engine)
        with Session(self.engine) as session:
            text = TextRecord(
                owner_id="alice",
                title="Synthetic",
                status="processed",
                total_sentences=2,
                completed_sentences=1,
                completed_sentence_indices=[0],
            )
            session.add(text)
            session.flush()
            assert text.id is not None
            self.text_id = text.id
            for paragraph, source in enumerate(["Der Hund.", "Die Katze."]):
                session.add(
                    SentenceRecord(
                        owner_id="alice",
                        text_id=text.id,
                        paragraph_index=paragraph,
                        sentence_index=0,
                        original_text=source,
                        translation="Old",
                        translation_hints=[
                            {
                                "words": source.rstrip(".").split(),
                                "hint": "old gloss",
                                "kind": "construction",
                                "reason": "Existing group",
                            }
                        ],
                        status="processed",
                    )
                )
            session.add(
                PracticeSentenceRecord(
                    owner_id="alice",
                    text_id=text.id,
                    sentence_index=0,
                    sentence="Er läuft.",
                    translation="He runs.",
                    translation_hints=[
                        {"words": ["Er"], "hint": "he"},
                        {"words": ["läuft"], "hint": "runs"},
                    ],
                )
            )
            session.commit()
        service = TextService(self.repo, Mock(), Mock(), Mock())
        self.enterContext(patch.object(texts, "text_service", service))
        app.app.dependency_overrides[get_current_owner_id] = lambda: "alice"
        self.addCleanup(app.app.dependency_overrides.pop, get_current_owner_id, None)
        self.client = TestClient(app.app)
        self.payload = {
            "target_type": "original",
            "sentence_index": 1,
            "source": "Die Katze.",
            "expected_translation": "Old",
            "expected_hints": ["old gloss"],
            "translation": "The cat.",
            "hints": ["the cat"],
        }

    def save(self, payload=None):
        return self.client.patch(
            f"/texts/{self.text_id}/annotations", json=payload or self.payload
        )

    def test_save_and_reload_keep_source_groups_other_paragraphs_and_progress(self):
        response = self.save()
        self.assertEqual(response.status_code, 200, response.text)
        data = self.client.get(f"/texts/{self.text_id}").json()["data"]
        self.assertEqual(data["completed_sentence_indices"], [0])
        sentences = [s for p in data["original_paragraphs"] for s in p["sentences"]]
        self.assertEqual(sentences[0]["translation"], "Old")
        self.assertEqual(sentences[1]["translation"], "The cat.")
        self.assertEqual(sentences[1]["text"], "Die Katze.")
        self.assertEqual(
            sentences[1]["translation_hints"][0],
            {
                "words": ["Die", "Katze"],
                "hint": "the cat",
                "kind": "construction",
                "reason": "Existing group",
            },
        )
        with Session(self.engine) as session:
            self.assertEqual(
                session.exec(select(PracticeSentenceRecord)).one().translation,
                "He runs.",
            )

    def test_generated_edit_preserves_originals(self):
        response = self.save(
            {
                "target_type": "generated",
                "sentence_index": 0,
                "source": "Er läuft.",
                "expected_translation": "He runs.",
                "expected_hints": ["he", "runs"],
                "translation": "He is running.",
                "hints": ["he", "is running"],
            }
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        self.assertEqual(data["practice_sentences"][0]["translation"], "He is running.")
        self.assertEqual(
            data["original_paragraphs"][0]["sentences"][0]["translation"], "Old"
        )

    def test_stale_source_and_annotations_conflict_instead_of_overwriting(self):
        self.assertEqual(
            self.save({**self.payload, "source": "Other sentence"}).status_code, 409
        )
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(
            self.save({**self.payload, "translation": "Stale correction"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.get(f"/texts/{self.text_id}").json()["data"][
                "original_paragraphs"
            ][1]["sentences"][0]["translation"],
            "The cat.",
        )

    def test_cross_owner_cannot_read_or_edit(self):
        app.app.dependency_overrides[get_current_owner_id] = lambda: "bob"
        self.assertEqual(self.save().status_code, 404)

    def test_malformed_edit_does_not_change_groups(self):
        self.assertEqual(self.save({**self.payload, "hints": []}).status_code, 400)
        self.assertEqual(
            self.save({**self.payload, "translation": "   "}).status_code, 422
        )
        self.assertEqual(self.save({**self.payload, "hints": [" "]}).status_code, 422)
        self.assertEqual(
            self.save({**self.payload, "words": ["Changed"]}).status_code, 422
        )

    def test_active_generation_blocks_edits(self):
        with Session(self.engine) as session:
            row = session.get(TextRecord, self.text_id)
            assert row is not None
            row.status = "processing"
            session.add(row)
            session.commit()
        self.assertEqual(self.save().status_code, 409)

    def test_retry_keeps_saved_exercises_and_regeneration_is_explicit(self):
        self.assertEqual(self.save().status_code, 200)
        self.repo.queue_enrichment(self.text_id, "alice")
        record = self.repo.load_one_text(self.text_id, "alice")
        assert record is not None
        self.assertFalse((record.intake_options or {}).get("regenerate_practice"))
        self.assertEqual(
            self.repo.load_practice_sentences(self.text_id, "alice")[0].translation,
            "He runs.",
        )
        self.repo.queue_enrichment(self.text_id, "alice", filtering_method="spacy")
        record = self.repo.load_one_text(self.text_id, "alice")
        assert record is not None and record.intake_options is not None
        self.assertTrue(record.intake_options["regenerate_practice"])

    def test_failed_job_waiting_for_retry_allows_correction_but_leased_job_does_not(
        self,
    ):
        from models.jobs import BackgroundJobRecord

        self.repo.queue_enrichment(self.text_id, "alice")
        self.repo.update_processing_state(
            self.text_id, "alice", "failed", "failed", "Temporary failure"
        )
        self.assertEqual(self.save().status_code, 200)
        with Session(self.engine) as session:
            job = session.exec(select(BackgroundJobRecord)).one()
            job.status = "leased"
            session.add(job)
            session.commit()
        payload = {
            **self.payload,
            "expected_translation": "The cat.",
            "expected_hints": ["the cat"],
        }
        self.assertEqual(self.save(payload).status_code, 409)
