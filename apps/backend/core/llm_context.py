"""Text association propagated through worker, asyncio and provider threads."""
from contextvars import ContextVar
from typing import Callable

llm_text_id: ContextVar[int | None] = ContextVar("llm_text_id", default=None)
llm_run_id: ContextVar[str | None] = ContextVar("llm_run_id", default=None)

# Worker-scoped callback; no text content is passed through transport status.
llm_capacity_wait: ContextVar[Callable[[bool], None] | None] = ContextVar("llm_capacity_wait", default=None)

# Recheck job ownership/deletion while requests are waiting for provider capacity.
llm_check_active: ContextVar[Callable[[], None] | None] = ContextVar("llm_check_active", default=None)
