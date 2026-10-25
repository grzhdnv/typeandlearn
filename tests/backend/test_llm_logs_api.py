"""Private request history, authoritative budgets and erasure through real routes."""
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, create_engine
sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))
from app import create_app
from core.settings import Settings
from api.routes import llm_logs, user
from models.llm_logs import LlmLogRecord
from models.providers import ProviderCallRecord
from models.cache import TokenUsageRecord
from models.texts import TextRecord
from repositories.text_repository import TextRepository
from repositories.llm_log_repository import LlmLogRepository
from core.llm_context import llm_text_id


class LlmLogsApiTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(f"sqlite:///{folder}/logs.sqlite", connect_args={"check_same_thread": False})
        SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.enterContext(mock.patch.object(llm_logs, "engine", self.engine))
        self.enterContext(mock.patch.object(user, "engine", self.engine))
        self.settings = Settings(daily_token_limit=100000, embedded_worker_enabled=False)
        self.client = TestClient(create_app(self.settings))
        self.addCleanup(self.client.close)
        self.headers = {"X-Owner-Id": "reader"}
        with Session(self.engine) as session:
            for index in range(28):
                session.add(LlmLogRecord(id=f"log-{index}", owner_id="reader", text_id=7, text_title="Synthetic",
                    provider="groq", model="test", task="translation", created_at=float(index), status="succeeded", request_body="PRIVATE PROMPT", response_body="PRIVATE RESPONSE"))
            session.add(LlmLogRecord(id="foreign", owner_id="other", provider="groq", model="test", task="metadata", created_at=100, request_body="FOREIGN PRIVATE"))
            session.commit()

    def test_list_detail_pagination_and_filters_are_owner_scoped(self):
        result = self.client.get("/llm-logs", headers=self.headers)
        self.assertEqual(result.headers["cache-control"], "no-store")
        data = result.json()
        self.assertEqual(data["total"], 28)
        self.assertEqual(len(data["items"]), 25)
        self.assertEqual(data["items"][0]["id"], "log-27")
        self.assertNotIn("PRIVATE", result.text)
        self.assertEqual(len(self.client.get("/llm-logs?offset=25", headers=self.headers).json()["items"]), 3)
        self.assertEqual(self.client.get("/llm-logs?text_id=8", headers=self.headers).json()["total"], 0)
        self.assertEqual(self.client.get("/llm-logs?status=failed", headers=self.headers).json()["total"], 0)
        self.assertEqual(self.client.get("/llm-logs?limit=101", headers=self.headers).status_code, 422)
        self.assertEqual(self.client.get("/llm-logs/foreign", headers=self.headers).status_code, 404)
        detail = self.client.get("/llm-logs/log-0", headers=self.headers)
        self.assertEqual(detail.json()["request_body"], "PRIVATE PROMPT")
        self.assertEqual(detail.headers["cache-control"], "no-store")
        self.assertNotIn("owner_id", detail.json())

    def test_daily_bar_uses_accounting_not_log_totals_and_retains_unknown_reservations(self):
        now = datetime.now(timezone.utc)
        with Session(self.engine) as session:
            session.add(TokenUsageRecord(owner_id="reader", provider="groq", model="test", total_tokens=300, created_at=now))
            session.add(TokenUsageRecord(owner_id="other", provider="groq", model="test", total_tokens=99999, created_at=now))
            session.add(TokenUsageRecord(owner_id="reader", provider="groq", model="test", total_tokens=99999, created_at=now - timedelta(days=1)))
            for status in ("reserved", "unknown", "succeeded"):
                session.add(ProviderCallRecord(id=status, owner_id="reader", provider="groq", model="test", task="translation", created_at=time.time(), tokens=100, status=status))
            session.commit()
        data = self.client.get("/llm-logs/usage", headers=self.headers).json()
        self.assertEqual((data["used"], data["pending"], data["limit"], data["remaining"]), (300, 200, 100000, 99500))
        self.assertEqual(datetime.fromisoformat(data["resets_at"]).hour, 0)

    def test_uncapped_usage_reports_no_fake_remaining_capacity(self):
        self.settings.daily_token_limit = 0
        with Session(self.engine) as session:
            session.add(TokenUsageRecord(owner_id="reader", provider="groq", model="test", total_tokens=120000,
                                         created_at=datetime.now(timezone.utc)))
            session.add(ProviderCallRecord(id="unknown", owner_id="reader", provider="groq", model="test", task="translation",
                                           created_at=time.time(), tokens=5000, status="unknown"))
            session.commit()
        data = self.client.get("/llm-logs/usage", headers=self.headers).json()
        self.assertEqual((data["used"], data["pending"]), (120000, 5000))
        self.assertIsNone(data["limit"])
        self.assertIsNone(data["remaining"])

    def test_account_export_and_erasure_remove_private_logs_preserve_quota(self):
        with Session(self.engine) as session:
            session.add(ProviderCallRecord(id="quota", owner_id="reader", provider="groq", model="test", task="translation", created_at=time.time(), tokens=100))
            session.commit()
        archive = self.client.get("/user/export", headers=self.headers).json()
        self.assertEqual(len(archive["llm_request_logs"]), 28)
        self.assertNotIn("FOREIGN PRIVATE", str(archive))
        self.assertEqual(self.client.delete("/user/account", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/llm-logs", headers=self.headers).json()["total"], 0)
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(LlmLogRecord, "foreign"))
            call = session.get(ProviderCallRecord, "quota")
            assert call is not None
            self.assertTrue(call.owner_id.startswith("erased:"))
            self.assertEqual(call.tokens, 100)

    def test_text_deletion_removes_logs_and_late_completion_cannot_recreate_them(self):
        repo = TextRepository(self.engine)
        source = repo.save_text(TextRecord(owner_id="reader", title="Delete me"))
        assert source.id
        token = llm_text_id.set(source.id)
        audit = LlmLogRepository(self.engine)
        try:
            log_id = audit.start("reader", "metadata", "groq", "test", "private source")
            self.assertTrue(log_id)
            self.assertEqual(audit.start("other", "metadata", "groq", "test", "foreign"), "")
            repo.delete_text(source.id, "reader")
            audit.finish(log_id, 200, "private response", 10)
            self.assertEqual(audit.start("reader", "metadata", "groq", "test", "late source"), "")
            self.assertEqual(self.client.get(f"/llm-logs/{log_id}", headers=self.headers).status_code, 404)
        finally:
            llm_text_id.reset(token)
