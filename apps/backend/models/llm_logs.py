"""Owner-private request content, separate from content-free quota records."""
from typing import Optional
from sqlalchemy import Column, Text
from sqlmodel import Field, SQLModel


class LlmLogRecord(SQLModel, table=True):
    __tablename__ = "llm_request_logs"  # pyright: ignore[reportAssignmentType]
    id: str = Field(primary_key=True)
    owner_id: str = Field(index=True)
    text_id: Optional[int] = Field(default=None, index=True, foreign_key="texts.id", ondelete="CASCADE")
    text_title: Optional[str] = None
    run_id: Optional[str] = None
    provider_call_id: Optional[str] = None
    provider: str
    model: str
    response_model: Optional[str] = None
    task: str
    created_at: float = Field(index=True)
    duration_ms: Optional[int] = None
    status: str = "in_progress"
    status_code: Optional[int] = None
    request_body: str = Field(sa_column=Column(Text, nullable=False))
    response_body: Optional[str] = Field(default=None, sa_column=Column(Text))
    error_type: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
