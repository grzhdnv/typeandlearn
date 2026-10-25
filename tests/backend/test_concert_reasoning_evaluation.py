"""Batch evaluation limits preserve real quota accounting and blinded candidates."""
import pathlib
import json
import sys
import tempfile
import unittest

from sqlmodel import Session, SQLModel, create_engine, select

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))
from scripts.evaluate_concert_reasoning import EvaluationGovernor, OWNER_PREFIX, PROFILES, candidate_from_responses, write_blind_packet
from core.settings import Settings
from models.providers import ProviderCallRecord
from services.provider_governor import ProviderBudgetExceeded


class ConcertEvaluationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(f"sqlite:///{directory}/ledger.sqlite")
        SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.governor = EvaluationGovernor(self.engine, Settings())

    def test_groq_batch_ceiling_retains_unknown_reservation(self):
        with Session(self.engine) as session:
            session.add(ProviderCallRecord(id="unknown", provider="groq", model="test",
                owner_id=OWNER_PREFIX + "groq-low", task="translation", created_at=1,
                status="unknown", tokens=99_000))
            session.commit()
        with self.assertRaises(ProviderBudgetExceeded) as error:
            self.governor.reserve("groq", "test", OWNER_PREFIX + "groq-high", "translation", 1000, 1000, 1000)
        self.assertEqual(error.exception.details["code"], "evaluation_token_limit")
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord)).all()
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].tokens, 99_000)
            self.assertEqual(calls[0].status, "unknown")

    def test_request_ceiling_cannot_be_bypassed_by_failed_calls(self):
        owner = OWNER_PREFIX + "dots-off"
        with Session(self.engine) as session:
            for index in range(24):
                session.add(ProviderCallRecord(id=str(index), provider="openrouter", model="test:free",
                    owner_id=owner, task="translation", created_at=1, status="failed", tokens=0))
            session.commit()
        with self.assertRaises(ProviderBudgetExceeded) as error:
            self.governor.reserve("openrouter", "test:free", owner, "translation", 100, 100, 100)
        self.assertEqual(error.exception.details["code"], "evaluation_call_limit")

    def test_shortlist_has_no_paid_fallback_and_candidate_is_task_scoped(self):
        self.assertTrue(all(model.startswith("groq:") or model.endswith(":free") for model, _ in PROFILES.values()))
        responses = [
            {"task": "translation", "choices": [{"content": '{"translation":"Candidate"}'}]},
            {"task": "translation_review", "choices": [{"content": '{"approved":true}'}]},
        ]
        self.assertEqual(candidate_from_responses("translation", responses), {"translation": "Candidate"})
        self.assertIsNone(candidate_from_responses("metadata", responses))

    def test_indexed_candidate_is_bound_before_blind_review(self):
        candidate = {"translation": "It beats for me", "translation_hints": [
            {"word_indices": [0], "hint": "for me it", "kind": "word", "reason": None},
            {"word_indices": [1], "hint": "beats", "kind": "word", "reason": None}]}
        responses = [{"task": "translation", "choices": [{"content": json.dumps(candidate)}]}]
        bound = candidate_from_responses("translation", responses, "Mir’s klopft.")
        self.assertIsNotNone(bound)
        assert bound is not None
        self.assertEqual(bound["translation_hints"][0]["words"], ["Mir's"])

    def test_blind_packet_removes_app_verdict_model_and_generator_rationale(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder)
            (path / "results.json").write_text(json.dumps([{
                "profile": "SECRET model profile", "model": "SECRET model", "status": "SECRET verdict",
                "case_id": "sample", "task": "translation", "seconds": 999,
                "source": {"source": "Der Hund läuft.", "language": "German"},
                "candidate": {"translation": "The dog runs.", "translation_hints": [{
                    "words": ["Hund"], "hint": "dog", "reason": "SECRET rationale", "kind": "word"}]},
            }]))
            write_blind_packet(path)
            packet = (path / "blind-candidates.json").read_text()
            self.assertNotIn("SECRET", packet)
            data = json.loads(packet)[0]
            self.assertEqual(data["candidate"]["hints"][0], {"hint_index": 0, "words": ["Hund"], "hint": "dog"})
            self.assertIn(data["id"], json.loads((path / "blind-mapping.json").read_text()))
