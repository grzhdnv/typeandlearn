"""Owner-scoped LLM history and authoritative daily allowance."""
from datetime import datetime, timedelta, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func
from sqlmodel import Session, col, select
from core.auth import get_current_owner_id
from core.database import engine
from models.cache import TokenUsageRecord
from models.llm_logs import LlmLogRecord
from models.providers import ProviderCallRecord

router = APIRouter(prefix="/llm-logs", tags=["llm logs"])


@router.get("/usage")
def usage(request: Request, response: Response, owner_id: Annotated[str, Depends(get_current_owner_id)]) -> dict:
    response.headers["Cache-Control"] = "no-store"
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with Session(engine) as session:
        used = session.exec(select(func.coalesce(func.sum(TokenUsageRecord.total_tokens), 0)).where(
            TokenUsageRecord.owner_id == owner_id, TokenUsageRecord.created_at >= today)).one()
        pending = session.exec(select(func.coalesce(func.sum(ProviderCallRecord.tokens), 0)).where(
            ProviderCallRecord.owner_id == owner_id, ProviderCallRecord.created_at >= today.timestamp(),
            col(ProviderCallRecord.status).in_(["reserved", "unknown"]))).one()
    limit = request.app.state.settings.daily_token_limit
    return {"used": int(used), "pending": int(pending), "limit": limit or None,
            "remaining": max(0, limit - int(used) - int(pending)) if limit else None,
            "resets_at": (today + timedelta(days=1)).isoformat()}


@router.get("")
def history(response: Response, owner_id: Annotated[str, Depends(get_current_owner_id)],
            limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
            text_id: int | None = Query(None), status: str | None = Query(None)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    columns = ["id", "text_id", "text_title", "run_id", "provider_call_id", "provider", "model", "response_model", "task", "created_at",
               "duration_ms", "status", "status_code", "error_type", "prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens", "estimated_cost_usd"]
    conditions = [LlmLogRecord.owner_id == owner_id]
    if text_id is not None:
        conditions.append(LlmLogRecord.text_id == text_id)
    if status:
        conditions.append(LlmLogRecord.status == status)
    with Session(engine) as session:
        total = session.exec(select(func.count()).select_from(LlmLogRecord).where(*conditions)).one()
        rows = session.exec(select(*(getattr(LlmLogRecord, name) for name in columns)).where(*conditions)
            .order_by(col(LlmLogRecord.created_at).desc(), col(LlmLogRecord.id).desc()).offset(offset).limit(limit)).all()
        return {"items": [dict(zip(columns, row)) for row in rows], "total": total, "offset": offset, "limit": limit}


@router.get("/{log_id}")
def detail(log_id: str, response: Response, owner_id: Annotated[str, Depends(get_current_owner_id)]) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with Session(engine) as session:
        row = session.exec(select(LlmLogRecord).where(LlmLogRecord.id == log_id, LlmLogRecord.owner_id == owner_id)).first()
        if row is None:
            raise HTTPException(404, "Request log not found")
        return row.model_dump(exclude={"owner_id"})
