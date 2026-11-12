"""Exercise actual admission, transport, logs and cancellation without live inference."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import httpx
import sqlmodel
from sqlmodel import Session, col, select

sys.path.append(str(Path(__file__).resolve().parents[2] / "apps/backend"))
from core.llm_context import llm_capacity_wait, llm_check_active
from core.settings import Settings
from models.llm_logs import LlmLogRecord
from models.providers import ProviderCallRecord
from repositories.job_repository import LeaseLostError
from services.llm_service import _GovernedTransport
from services.openrouter_policy import FREE_ROUTING
from services.provider_governor import ProviderGovernor


MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"


class RequestPacingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {}, clear=True))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = sqlmodel.create_engine(f"sqlite:///{directory}/pacing.sqlite", connect_args={"check_same_thread": False})
        sqlmodel.SQLModel.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.clock = 1_800_000_000.0
        self.settings = Settings(openrouter_rpm=20, openrouter_rpd=0,
                                 openrouter_max_wait_seconds=0, daily_token_limit=1_000_000)
        self.governor = ProviderGovernor(self.engine, self.settings, lambda: self.clock)
        self.sent = []
        self.real_sleep = asyncio.sleep

    def handler(self, request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": MODEL,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools", "tool_choice", "reasoning"]}]})
        self.sent.append(request)
        return httpx.Response(200, json={"model": MODEL, "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    def transport(self, handler=None):
        return _GovernedTransport(httpx.MockTransport(handler or self.handler), self.governor, self.settings)

    def request(self):
        return httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions", json={
            "model": MODEL, "messages": [{"role": "user", "content": "Synthetic test."}],
            "provider": FREE_ROUTING, "reasoning": {"enabled": False}, "max_tokens": 10,
        })

    async def advance(self, seconds):
        self.clock += seconds
        await self.real_sleep(0)

    def test_113_requests_with_15_workers_queue_across_windows_without_429_or_fallback(self):
        waits = []
        async def scenario():
            transport = self.transport()
            semaphore = asyncio.Semaphore(15)
            token = llm_capacity_wait.set(waits.append)
            async def send():
                async with semaphore:
                    return await transport.handle_async_request(self.request())
            try:
                with mock.patch("services.llm_service.asyncio.sleep", side_effect=self.advance):
                    responses = await asyncio.gather(*(send() for _ in range(113)))
                self.assertTrue(all(response.status_code == 200 for response in responses))
            finally:
                llm_capacity_wait.reset(token)
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(len(self.sent), 113)
        self.assertGreater(self.clock, 1_800_000_300)
        self.assertGreater(waits.count(True), 0)
        self.assertEqual(waits.count(True), waits.count(False))
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord).order_by(col(ProviderCallRecord.created_at))).all()
            logs = session.exec(select(LlmLogRecord)).all()
            self.assertEqual(len(calls), 113)
            self.assertTrue(all(c.provider == "openrouter" and c.status == "succeeded" for c in calls))
            self.assertTrue(all(c.cost_microusd == 0 for c in calls))
            self.assertEqual(len(logs), 113)
            self.assertTrue(all(log.status == "succeeded" and log.status_code == 200 for log in logs))
            for index in range(self.settings.openrouter_rpm, len(calls)):
                self.assertGreater(calls[index].created_at - calls[index - self.settings.openrouter_rpm].created_at, 60)

    def test_deleted_or_reassigned_job_aborts_wait_without_dispatch(self):
        self.settings.openrouter_rpm = 1
        self.governor.reserve("openrouter", MODEL, "reader", "translation", 1, 1, 1)
        waits = []
        checks = 0
        def check_active():
            nonlocal checks
            checks += 1
            if checks >= 2:
                raise LeaseLostError("Text was deleted")
        async def scenario():
            transport = self.transport()
            wait_token = llm_capacity_wait.set(waits.append)
            check_token = llm_check_active.set(check_active)
            try:
                with mock.patch("services.llm_service.asyncio.sleep", side_effect=self.advance):
                    with self.assertRaises(LeaseLostError):
                        await transport.handle_async_request(self.request())
            finally:
                llm_check_active.reset(check_token)
                llm_capacity_wait.reset(wait_token)
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(self.sent, [])
        self.assertEqual(waits, [True, False])
        with Session(self.engine) as session:
            self.assertEqual(len(session.exec(select(ProviderCallRecord)).all()), 1)

    def test_task_cancellation_clears_queue_status_without_dispatch(self):
        self.settings.openrouter_rpm = 1
        self.governor.reserve("openrouter", MODEL, "reader", "translation", 1, 1, 1)
        waits = []
        async def cancelled(_):
            raise asyncio.CancelledError()
        async def scenario():
            transport = self.transport()
            token = llm_capacity_wait.set(waits.append)
            try:
                with mock.patch("services.llm_service.asyncio.sleep", side_effect=cancelled):
                    with self.assertRaises(asyncio.CancelledError):
                        await transport.handle_async_request(self.request())
            finally:
                llm_capacity_wait.reset(token)
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(self.sent, [])
        self.assertEqual(waits, [True, False])

    def test_daily_allowance_still_stops_instead_of_waiting_until_tomorrow(self):
        self.settings.openrouter_rpd = 1
        async def scenario():
            transport = self.transport()
            try:
                first = await transport.handle_async_request(self.request())
                self.assertEqual(first.status_code, 200)
                with mock.patch("services.llm_service.asyncio.sleep", new_callable=mock.AsyncMock) as sleep:
                    second = await transport.handle_async_request(self.request())
                self.assertEqual(second.status_code, 429)
                sleep.assert_not_awaited()
            finally:
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(len(self.sent), 1)

    def test_upstream_429_cooldown_is_respected_and_not_treated_as_local_minute_wait(self):
        def handler(request):
            response = self.handler(request)
            return response if request.method == "GET" else httpx.Response(429, headers={"retry-after": "90"}, json={"error": {"message": "upstream quota"}})
        async def scenario():
            transport = self.transport(handler)
            try:
                first = await transport.handle_async_request(self.request())
                self.assertEqual(first.status_code, 429)
                with mock.patch("services.llm_service.asyncio.sleep", new_callable=mock.AsyncMock) as sleep:
                    second = await transport.handle_async_request(self.request())
                self.assertEqual(second.status_code, 429)
                sleep.assert_not_awaited()
            finally:
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(len(self.sent), 1)

    def test_local_minute_wait_reports_real_reset_and_global_scope(self):
        self.settings.openrouter_rpm = 1
        self.governor.reserve("openrouter", MODEL, "first-owner", "translation", 1, 1, 1)
        self.clock += 15
        from services.provider_governor import QuotaUnavailable
        with self.assertRaises(QuotaUnavailable) as error:
            self.governor.reserve("openrouter", MODEL, "second-owner", "translation", 1, 1, 1)
        self.assertEqual(error.exception.scope, "minute")
        self.assertAlmostEqual(error.exception.wait_seconds, 45.05, places=2)

    def test_application_token_budget_still_blocks_before_dispatch(self):
        self.settings.daily_token_limit = 1
        async def scenario():
            transport = self.transport()
            try:
                response = await transport.handle_async_request(self.request())
                self.assertEqual(response.status_code, 402)
                self.assertEqual(json.loads(response.content)["error"]["code"], "daily_token_limit")
            finally:
                await transport.aclose()
        asyncio.run(scenario())
        self.assertEqual(self.sent, [])
