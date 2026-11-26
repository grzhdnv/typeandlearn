"""Private provider history. Never captures authorization headers."""
import json
import time
from uuid import uuid4
from sqlalchemy import Engine
from sqlmodel import Session, select
from core.llm_context import llm_run_id, llm_text_id
from models.llm_logs import LlmLogRecord
from models.providers import ProviderCallRecord
from models.texts import TextRecord


class LlmLogRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def _lock(self, session: Session) -> None:
        if self.engine.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")

    def start(self, owner: str, task: str, provider: str, model: str, body: str) -> str:
        with Session(self.engine) as session:
            self._lock(session)
            text_id = llm_text_id.get()
            source = session.exec(select(TextRecord).where(TextRecord.id == text_id, TextRecord.owner_id == owner).with_for_update()).first() if text_id is not None else None
            # A deleted or foreign text must not create retained orphan content.
            if text_id is not None and source is None:
                return ""
            record = LlmLogRecord(id=uuid4().hex, owner_id=owner, text_id=text_id,
                text_title=source.title if source else None, run_id=llm_run_id.get(),
                provider=provider, model=model, task=task, created_at=time.time(), request_body=body)
            session.add(record)
            session.commit()
            return record.id

    def attach_call(self, log_id: str, call_id: str) -> None:
        with Session(self.engine) as session:
            self._lock(session)
            row = session.exec(select(LlmLogRecord).where(LlmLogRecord.id == log_id).with_for_update()).first()
            if row:
                row.provider_call_id = call_id
                session.add(row)
                session.commit()

    def finish(self, log_id: str, status_code: int | None, response: str | None,
               duration_ms: int, error_type: str | None = None) -> None:
        with Session(self.engine) as session:
            self._lock(session)
            row = session.exec(select(LlmLogRecord).where(LlmLogRecord.id == log_id).with_for_update()).first()
            if row is None:
                return  # The text/account may have been deleted during inference.
            row.duration_ms, row.status_code = duration_ms, status_code
            row.response_body, row.error_type = response, error_type
            row.status = "unknown" if status_code is None else "succeeded" if status_code < 400 else "failed"
            try:
                data = json.loads(response or "{}")
            except (ValueError, TypeError):
                data = {}
            if row.provider == "typesafe" and error_type and status_code is not None and status_code < 400:
                row.status = "failed"
            if isinstance(data, dict):
                error = data.get("error")
                if isinstance(error, dict) and error.get("type") == "typeandlearn_policy":
                    row.status = "blocked"
                usage = data.get("usage")
                if isinstance(usage, dict):
                    def number(key):
                        value = usage.get(key)
                        return max(0, int(value)) if isinstance(value, (int, float)) else None
                    row.prompt_tokens, row.completion_tokens = number("prompt_tokens"), number("completion_tokens")
                    if row.provider == "typesafe":
                        row.prompt_tokens, row.completion_tokens = number("input_tokens"), number("output_tokens")
                    if row.prompt_tokens is not None and row.completion_tokens is not None:
                        row.total_tokens = row.prompt_tokens + row.completion_tokens
                    details = usage.get("prompt_tokens_details")
                    row.cached_tokens = number("prompt_cache_hit_tokens")
                    if row.cached_tokens is None and isinstance(details, dict):
                        cached = details.get("cached_tokens")
                        row.cached_tokens = max(0, int(cached)) if isinstance(cached, (int, float)) else None
                row.response_model = str(data["model"]) if data.get("model") else None
            call = session.get(ProviderCallRecord, row.provider_call_id) if row.provider_call_id else None
            if call and call.status in ("succeeded", "failed"):
                row.estimated_cost_usd = call.cost_microusd / 1_000_000
            session.add(row)
            session.commit()
