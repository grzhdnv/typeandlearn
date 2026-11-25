"""Content-free explanations for enrichment failures; never expose provider bodies."""

from datetime import datetime, timezone
import math

import httpx
from groq import APIConnectionError as GroqConnectionError
from openai import APIConnectionError as OpenAIConnectionError
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior

from repositories.cache_repository import DailyBudgetExceededError
from schemas.quality import LearningQualityError
from services.azure_alignment import TranslationNeedsReview
from services.provider_errors import is_structured_output_failure
from services.provider_governor import ProviderBudgetExceeded


def _policy_message(data: dict) -> str | None:
    """Read only known policy codes and bounded numeric fields from our transport."""
    code = data.get("code")
    if not isinstance(code, str):
        return None
    reset = ""
    stamp = data.get("reset_at")
    if isinstance(stamp, (int, float)) and math.isfinite(stamp) and 0 < stamp < 253402300800:
        reset = f" Allowance resets at {datetime.fromtimestamp(stamp, timezone.utc):%Y-%m-%d %H:%M} UTC."
    def number(name: str) -> int | None:
        value = data.get(name)
        return value if type(value) is int and 0 <= value <= 10**12 else None
    if code == "azure_character_limit":
        return "The configured Azure character allowance cannot fit this request. Your source and saved translations are preserved."
    if code == "uncertain_provider_request":
        return "An earlier provider request has an uncertain outcome. Review its log before authorizing replay; it may be billed twice."
    if code == "azure_uncertain_request":
        return "An earlier Azure request has an uncertain outcome. Review its log before retrying; automatic replay is blocked."
    if code == "daily_token_limit":
        values = [number(name) for name in ("used", "pending", "required", "limit")]
        details = ""
        if all(value is not None for value in values):
            used, pending, required, limit = values
            details = f" (used {used:,}; reserved {pending:,}; request reserves up to {required:,}; daily limit {limit:,} tokens)"
        return f"The remaining daily AI token allowance cannot fit this request{details}.{reset} Retry after the reset or when pending requests finish."
    if code in {"deepseek_daily_limit", "deepseek_monthly_limit"}:
        window = "daily" if code == "deepseek_daily_limit" else "monthly"
        return f"The paid fallback's {window} spending limit cannot fit this request.{reset} Retry after the allowance resets."
    if code == "provider_quota":
        wait = number("retry_after_seconds")
        timing = f" in about {wait:,} seconds" if wait is not None else " later"
        return f"The AI provider is temporarily rate-limited. Retry enrichment{timing}."
    if code == "provider_unavailable":
        return "The configured AI model is unavailable or no longer meets its routing requirements. Check the provider configuration before retrying."
    if code == "provider_request_capacity":
        return "This request exceeds the AI provider's per-minute capacity. Use a provider with a larger allowance or a shorter sentence."
    if code == "input_size_limit":
        return "This AI request exceeds the input-size limit. Try a shorter text or a smaller vocabulary selection."
    return None


def enrichment_failure_message(error: BaseException) -> str | None:
    """Classify wrapped SDK failures without persisting prompts, keys or raw errors."""
    seen: set[int] = set()
    cause: BaseException | None = error
    connection_error = False
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, TranslationNeedsReview):
            return str(cause)
        if isinstance(cause, LearningQualityError):
            return "The AI content did not pass learning-quality review after one revision. Retry enrichment; your source and previously saved results are preserved."
        if isinstance(cause, ProviderBudgetExceeded):
            return _policy_message(cause.details) or "The AI spending allowance is unavailable. Check the configured limits before retrying."
        if isinstance(cause, DailyBudgetExceededError):
            return "The daily AI token allowance has been reached. It resets at 00:00 UTC; retry enrichment after the reset."
        if isinstance(cause, ModelHTTPError):
            body = cause.body
            if is_structured_output_failure(cause.status_code, body):
                return "The AI provider could not produce output matching the response schema. Retry enrichment; your source and previously saved results are preserved."
            if isinstance(body, dict):
                data = body.get("error", body)
                if isinstance(data, dict) and data.get("type") == "typeandlearn_policy":
                    message = _policy_message(data)
                    if message:
                        return message
            if cause.status_code in (401, 403):
                return "The AI provider rejected its credentials or access permissions. Check the provider configuration before retrying."
            if cause.status_code == 402:
                return "The AI provider reports a billing or credit problem. Check its balance and billing settings before retrying."
            if cause.status_code == 429:
                return "The AI provider is temporarily rate-limited. Retry enrichment later."
            if cause.status_code in (408, 500, 502, 503, 504):
                return "The AI provider is temporarily unavailable. Retry enrichment later."
            return "The AI provider rejected this request. Check the model and provider configuration before retrying."
        if isinstance(cause, UnexpectedModelBehavior):
            return "The AI response failed response validation after a repair attempt. Retry enrichment; repeated failures require reviewing the model output."
        if isinstance(cause, (httpx.TransportError, GroqConnectionError, OpenAIConnectionError)):
            connection_error = True
        cause = cause.__cause__ or cause.__context__
    return "Could not connect to the AI provider. Check the connection and retry enrichment." if connection_error else None
