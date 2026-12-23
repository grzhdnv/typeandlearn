"""Transactional quota and spend reservations; never stores learning content."""

from __future__ import annotations

import math
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Literal
from uuid import uuid4

from sqlalchemy import Engine, case, func, text
from sqlmodel import Session, select, col

from core.settings import Settings
from core.work_context import work_lease, defer_capacity
from models.jobs import BackgroundJobRecord, utc_now
from models.cache import TokenUsageRecord
from models.providers import ProviderCallRecord, ProviderGateRecord
from services.provider_errors import is_structured_output_failure


PENDING_CALL_STATUSES = ("reserved", "unknown", "replay_authorized")


def pending_tokens_for_owner(session: Session, owner_id: str, day_start: float) -> int:
    """Return owner's unfinalized/uncertain token reservations since UTC day_start."""
    pending = session.exec(select(func.coalesce(func.sum(ProviderCallRecord.tokens), 0)).where(
        ProviderCallRecord.owner_id == owner_id,
        ProviderCallRecord.created_at >= day_start,
        col(ProviderCallRecord.status).in_(PENDING_CALL_STATUSES),
    )).one()
    return int(pending)


class QuotaUnavailable(RuntimeError):
    def __init__(self, wait_seconds: float, *, scope: Literal["provider", "minute", "daily"] = "provider"):
        super().__init__("Provider allowance temporarily exhausted")
        self.wait_seconds = max(0.05, wait_seconds)
        self.scope = scope


class ProviderBudgetExceeded(RuntimeError):
    def __init__(self, message: str, *, code: str = "provider_budget", **details: int | float | str):
        super().__init__(message)
        self.details = {"code": code, **details}


def duration_seconds(value: str) -> float:
    try:
        return max(0, float(value))
    except ValueError:
        parts = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", value)
        return sum(float(number) * {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}[unit] for number, unit in parts)


class ProviderGovernor:
    def __init__(self, engine: Engine, settings: Settings, clock: Callable[[], float] = time.time):
        self.engine = engine
        self.settings = settings
        self.clock = clock

    def _lock(self, session: Session) -> None:
        if self.engine.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        elif self.engine.dialect.name == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(76239402)"))
        else:
            raise ValueError("Provider reservations require SQLite or PostgreSQL")

    @staticmethod
    def _totals(session: Session, provider: str, since: float) -> tuple[int, int, int]:
        result = session.exec(select(
            func.count(), func.coalesce(func.sum(ProviderCallRecord.tokens), 0),
            func.coalesce(func.sum(ProviderCallRecord.cost_microusd), 0),
        ).where(ProviderCallRecord.provider == provider, ProviderCallRecord.created_at >= since)).one()
        return int(result[0]), int(result[1]), int(result[2])

    def _cost(self, provider: str, inputs: int, outputs: int, cached: int = 0) -> int:
        if provider != "deepseek":
            return 0  # Groq free allowance and the guarded free-only OpenRouter adapter.
        cfg = self.settings
        cached = min(max(cached, 0), inputs)
        return math.ceil((inputs - cached) * cfg.deepseek_input_usd_per_mtok
                         + cached * cfg.deepseek_cached_input_usd_per_mtok
                         + outputs * cfg.deepseek_output_usd_per_mtok)

    @staticmethod
    def _check_work_replay(session: Session, owner: str) -> None:
        lease = work_lease.get()
        if lease is None or not defer_capacity.get():
            return
        job = session.get(BackgroundJobRecord, lease.job_id)
        if job is None:
            from core.work_context import LeaseLostError
            raise LeaseLostError("Work was deleted before admission")
        leased_until = job.leased_until
        if leased_until is not None and leased_until.tzinfo is None:
            leased_until = leased_until.replace(tzinfo=timezone.utc)
        if (
            job.worker_id != lease.worker_id
            or job.status != "leased"
            or job.work_identity != lease.identity
            or leased_until is None
            or leased_until <= utc_now()
        ):
            from core.work_context import LeaseLostError
            raise LeaseLostError("Worker no longer owns this work")
        calls = session.exec(select(ProviderCallRecord).where(
            ProviderCallRecord.background_work_key == lease.identity, ProviderCallRecord.owner_id == owner,
            col(ProviderCallRecord.status).in_(["unknown", "reserved", "succeeded"]))).all()
        claimed_at = (job.payload or {}).get("claimed_at")
        if isinstance(claimed_at, (int, float)):
            stamp = float(claimed_at)
        else:
            stamp = job.updated_at.replace(tzinfo=timezone.utc).timestamp() if job.updated_at.tzinfo is None else job.updated_at.timestamp()
        for call in calls:
            if call.status in {"unknown", "reserved"} or call.created_at < stamp:
                raise ProviderBudgetExceeded("Earlier attempt requires replay review", code="uncertain_provider_request")

    def reserve(self, provider: str, model: str, owner: str, task: str,
                input_bound: int, token_estimate: int, max_output: int) -> str:
        if provider not in ("groq", "deepseek", "openrouter", "typesafe"):
            raise ValueError("Unsupported quota provider")
        if provider == "openrouter" and not model.endswith(":free"):
            raise ValueError("OpenRouter quota policy permits only :free models")
        now = self.clock()
        today = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        day_start = today.timestamp()
        month_start = today.replace(day=1).timestamp()
        reservation_tokens = (input_bound if provider == "deepseek" else token_estimate) + max_output
        cost_bound = self._cost(provider, input_bound, max_output)
        with Session(self.engine) as session:
            self._lock(session)
            self._check_work_replay(session, owner)
            gate = session.get(ProviderGateRecord, provider) or ProviderGateRecord(provider=provider)
            if now < gate.cooldown_until:
                raise QuotaUnavailable(gate.cooldown_until - now)
            if now >= gate.tokens_reset_at:
                gate.tokens_remaining = None
            if now >= gate.requests_reset_at:
                gate.requests_remaining = None

            if provider == "groq":
                minute_requests, minute_tokens, _ = self._totals(session, provider, now - 60)
                daily_requests, daily_tokens, _ = self._totals(session, provider, day_start)
                cfg = self.settings
                if reservation_tokens > cfg.groq_tpm:
                    raise ProviderBudgetExceeded("Request exceeds Groq minute capacity", code="provider_request_capacity",
                                                 required=reservation_tokens, limit=cfg.groq_tpm)
                if daily_requests >= cfg.groq_rpd or daily_tokens + reservation_tokens > cfg.groq_tpd:
                    raise QuotaUnavailable(day_start + 86400 - now)
                if minute_requests >= cfg.groq_rpm or minute_tokens + reservation_tokens > cfg.groq_tpm:
                    calls = session.exec(select(ProviderCallRecord).where(
                        ProviderCallRecord.provider == provider, ProviderCallRecord.created_at >= now - 60,
                    ).order_by(ProviderCallRecord.created_at)).all()  # pyright: ignore[reportArgumentType]
                    remaining_requests, remaining_tokens = minute_requests, minute_tokens
                    for call in calls:
                        remaining_requests -= 1
                        remaining_tokens -= call.tokens
                        if remaining_requests < cfg.groq_rpm and remaining_tokens + reservation_tokens <= cfg.groq_tpm:
                            raise QuotaUnavailable(max(0.05, call.created_at + 60 - now + 0.05))
                    raise QuotaUnavailable(60)
                if gate.requests_remaining is not None and gate.requests_remaining <= 0:
                    raise QuotaUnavailable(gate.requests_reset_at - now)
                if gate.tokens_remaining is not None and reservation_tokens > gate.tokens_remaining:
                    raise QuotaUnavailable(gate.tokens_reset_at - now)
                if gate.tokens_remaining is not None:
                    gate.tokens_remaining -= reservation_tokens
                if gate.requests_remaining is not None:
                    gate.requests_remaining -= 1
            elif provider == "openrouter":
                if self.settings.openrouter_rpd > 0 and self._totals(session, provider, day_start)[0] >= self.settings.openrouter_rpd:
                    raise QuotaUnavailable(day_start + 86400 - now, scope="daily")
                if self._totals(session, provider, now - 60)[0] >= self.settings.openrouter_rpm:
                    oldest = session.exec(select(func.min(ProviderCallRecord.created_at)).where(
                        ProviderCallRecord.provider == provider,
                        ProviderCallRecord.created_at >= now - 60,
                    )).one()
                    # Ordinary rolling-window admission, not an upstream failure.
                    # Keep a small margin because the quota window includes its boundary.
                    raise QuotaUnavailable((float(oldest) + 60 - now + .05) if oldest is not None else 1,
                                           scope="minute")
            elif provider == "deepseek":
                daily_cost = self._totals(session, provider, day_start)[2]
                monthly_cost = self._totals(session, provider, month_start)[2]
                if daily_cost + cost_bound > round(self.settings.deepseek_daily_usd * 1_000_000):
                    raise ProviderBudgetExceeded(
                        "DeepSeek daily fallback budget exhausted", code="deepseek_daily_limit",
                        reset_at=day_start + 86400,
                    )
                if monthly_cost + cost_bound > round(self.settings.deepseek_monthly_usd * 1_000_000):
                    next_month = month_start + 32 * 86400
                    reset = datetime.fromtimestamp(next_month, timezone.utc).replace(day=1)
                    raise ProviderBudgetExceeded(
                        "DeepSeek monthly fallback budget exhausted", code="deepseek_monthly_limit",
                        reset_at=reset.timestamp(),
                    )

            pending = pending_tokens_for_owner(session, owner, day_start)
            used = session.exec(select(func.coalesce(func.sum(TokenUsageRecord.total_tokens), 0)).where(
                TokenUsageRecord.owner_id == owner, TokenUsageRecord.created_at >= today,
            )).one()
            if self.settings.daily_token_limit > 0 and int(pending) + int(used) + reservation_tokens > self.settings.daily_token_limit:
                raise ProviderBudgetExceeded(
                    "Daily application token budget exhausted", code="daily_token_limit",
                    used=int(used), pending=int(pending), required=reservation_tokens,
                    limit=self.settings.daily_token_limit, reset_at=(today + timedelta(days=1)).timestamp(),
                )

            call_id = uuid4().hex
            session.add(gate)
            session.add(ProviderCallRecord(id=call_id, background_job_id=lease.job_id if (lease := work_lease.get()) else None, background_work_key=lease.identity if lease else None, provider=provider, model=model,
                        owner_id=owner, task=task, created_at=now, tokens=reservation_tokens,
                        cost_microusd=cost_bound))
            session.commit()
            return call_id

    def reserve_characters(self, owner: str, characters: int, request_hash: str) -> str:
        if not 0 < characters <= self.settings.azure_request_character_limit:
            raise ProviderBudgetExceeded("Azure request character limit exceeded", code="provider_request_capacity")
        now = self.clock()
        month_start = datetime.fromtimestamp(now, timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        with Session(self.engine) as session:
            self._lock(session)
            self._check_work_replay(session, owner)
            gate = session.get(ProviderGateRecord, "azure")
            if gate is not None and gate.cooldown_until > now:
                raise QuotaUnavailable(gate.cooldown_until - now)
            uncertain = session.exec(select(ProviderCallRecord).where(
                ProviderCallRecord.provider == "azure", ProviderCallRecord.owner_id == owner,
                ProviderCallRecord.request_hash == request_hash,
                ProviderCallRecord.status.in_(["reserved", "unknown"]),  # pyright: ignore
            )).first()
            if uncertain:
                if uncertain.status == "reserved" and now - uncertain.created_at < 60:
                    raise QuotaUnavailable(0.25)
                raise ProviderBudgetExceeded("Prior Azure request has an uncertain outcome; inspect its log before retrying", code="azure_uncertain_request", call_id=uncertain.id)
            used = session.exec(select(func.coalesce(func.sum(case(
                (col(ProviderCallRecord.metered_characters) > col(ProviderCallRecord.characters), col(ProviderCallRecord.metered_characters)),
                else_=col(ProviderCallRecord.characters))), 0)).where(
                    ProviderCallRecord.provider == "azure", ProviderCallRecord.created_at >= month_start)).one()  # pyright: ignore
            if int(used) + characters > self.settings.azure_monthly_character_limit:
                if characters > self.settings.azure_monthly_character_limit:
                    raise ProviderBudgetExceeded("Request exceeds the configured Azure allowance", code="provider_request_capacity")
                current = datetime.fromtimestamp(now, timezone.utc)
                reset = current.replace(year=current.year + (current.month == 12), month=current.month % 12 + 1, day=1, hour=0, minute=0, second=0, microsecond=0)
                raise ProviderBudgetExceeded("Azure monthly application character allowance reached", code="azure_character_limit", reset_at=reset.timestamp())
            call_id = uuid4().hex
            session.add(ProviderCallRecord(id=call_id, background_job_id=lease.job_id if (lease := work_lease.get()) else None, background_work_key=lease.identity if lease else None, provider="azure", model="general", owner_id=owner,
                task="translation_aligned", created_at=now, tokens=0, characters=characters, request_hash=request_hash))
            session.commit()
            return call_id

    def cancel_undispatched(self, call_id: str) -> None:
        """Release only a local reservation whose caller has not dispatched HTTP."""
        with Session(self.engine) as session:
            self._lock(session)
            row = session.get(ProviderCallRecord, call_id)
            if row is not None and row.status == "reserved":
                row.status, row.tokens, row.cost_microusd = "cancelled", 0, 0
                session.add(row)
                session.commit()

    def cancel_undispatched_characters(self, call_id: str) -> None:
        """Release only a local reservation whose caller has not dispatched HTTP."""
        with Session(self.engine) as session:
            self._lock(session)
            row = session.get(ProviderCallRecord, call_id)
            if row is not None and row.provider == "azure" and row.status == "reserved":
                row.status, row.characters, row.metered_characters = "cancelled", 0, 0
                session.add(row)
                session.commit()

    def finish_characters(self, call_id: str, status_code: int | None, metered: int | None = None,
                          retry_after: float = 1) -> None:
        with Session(self.engine) as session:
            self._lock(session)
            row = session.get(ProviderCallRecord, call_id)
            if row is None or row.provider != "azure" or row.status != "reserved":
                return
            row.status_code = status_code
            row.status = "unknown" if status_code is None else "succeeded" if status_code < 400 else "failed"
            row.metered_characters = metered
            # Conservatively retain reserved characters even if a rejection reports no usage.
            if status_code == 429:
                gate = session.get(ProviderGateRecord, "azure") or ProviderGateRecord(provider="azure")
                gate.cooldown_until = max(gate.cooldown_until, self.clock() + max(1, min(3600, retry_after)))
                session.add(gate)
            session.add(row)
            session.commit()

    def finish(self, call_id: str, status_code: int | None, body: dict | None = None,
               headers: dict[str, str] | None = None) -> None:
        now = self.clock()
        body = body or {}
        headers = headers or {}
        with Session(self.engine) as session:
            self._lock(session)
            call = session.get(ProviderCallRecord, call_id)
            if call is None or call.status != "reserved":
                return
            reserved_tokens = call.tokens
            call.status_code = status_code
            usage = body.get("usage")
            prompt_key, completion_key = (
                ("input_tokens", "output_tokens") if call.provider == "typesafe" else ("prompt_tokens", "completion_tokens")
            )
            if (
                isinstance(usage, dict)
                and isinstance(usage.get(prompt_key), (int, float))
                and isinstance(usage.get(completion_key), (int, float))
            ):
                inputs, outputs = max(0, int(usage[prompt_key])), max(0, int(usage[completion_key]))
                details = usage.get("prompt_tokens_details") or {}
                cached = int(usage.get("prompt_cache_hit_tokens") or details.get("cached_tokens") or 0)
                call.tokens = max(0, inputs + outputs - (cached if call.provider == "groq" else 0))
                call.cost_microusd = self._cost(call.provider, inputs, outputs, cached)
                if call.provider == "openrouter" and usage.get("cost") is not None:
                    call.cost_microusd = max(0, math.ceil(float(usage["cost"]) * 1_000_000))
                call.response_model = str(body.get("model") or call.model)
                call.status = "succeeded" if status_code is not None and status_code < 400 else "failed"
                session.add(TokenUsageRecord(
                    owner_id=call.owner_id, provider=call.provider, model=call.response_model,
                    prompt_tokens=inputs, completion_tokens=outputs, total_tokens=inputs + outputs,
                    estimated_cost_usd=call.cost_microusd / 1_000_000,
                    created_at=datetime.fromtimestamp(now, timezone.utc),
                ))
            elif is_structured_output_failure(status_code, body):
                call.status = "unknown"  # A model generated output; usage/billing was not reported.
            elif status_code in (400, 401, 402, 403, 404, 413, 422, 429):
                call.tokens, call.cost_microusd, call.status = 0, 0, "failed"
            else:
                # Keep the reservation if billing is unknown (timeout/crash/missing usage).
                call.status = "unknown"

            gate = session.get(ProviderGateRecord, call.provider) or ProviderGateRecord(provider=call.provider)
            if call.provider == "groq":
                if gate.tokens_remaining is not None:
                    gate.tokens_remaining += reserved_tokens - call.tokens
                for kind in ("tokens", "requests"):
                    remaining = headers.get(f"x-ratelimit-remaining-{kind}")
                    reset = headers.get(f"x-ratelimit-reset-{kind}")
                    if remaining is not None and reset:
                        current = getattr(gate, f"{kind}_remaining")
                        reset_at = getattr(gate, f"{kind}_reset_at")
                        try:
                            value = int(remaining)
                        except ValueError:
                            continue  # A malformed optional header must not lose usage accounting.
                        setattr(gate, f"{kind}_remaining", min(current, value) if current is not None and now < reset_at else value)
                        setattr(gate, f"{kind}_reset_at", now + duration_seconds(reset))
            if status_code == 429 and call.provider == "openrouter":
                # Accept epoch reset timestamps in milliseconds or seconds.
                try:
                    reset = float(headers.get("x-ratelimit-reset", "0"))
                    if reset > 100_000_000_000:
                        reset /= 1000
                    gate.cooldown_until = max(gate.cooldown_until, reset)
                except ValueError:
                    pass
            if status_code == 429:
                retry = headers.get("retry-after", "1")
                try:
                    delay = float(retry)
                except ValueError:
                    try:
                        delay = parsedate_to_datetime(retry).timestamp() - now
                    except (ValueError, TypeError):
                        delay = 1
                gate.cooldown_until = max(gate.cooldown_until, now + max(1, delay))
            elif status_code in (500, 502, 503, 504):
                gate.cooldown_until = max(gate.cooldown_until, now + 5)
            session.add(gate)
            session.add(call)
            session.commit()
