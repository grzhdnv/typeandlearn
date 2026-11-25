"""Content-free retry decisions. Provider bodies and prompts never become job errors."""
from dataclasses import dataclass
from datetime import timedelta
import math

from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior

from models.jobs import utc_now
from repositories.cache_repository import DailyBudgetExceededError
from schemas.quality import LearningQualityError
from services.dictionary_service import DictionaryLookupUnavailable
from services.azure_alignment import TranslationNeedsReview
from services.enrichment_errors import enrichment_failure_message
from services.preprocessing_service import MissingLanguageModelError
from services.provider_governor import ProviderBudgetExceeded, QuotaUnavailable


@dataclass(frozen=True)
class WorkDecision:
    state: str
    code: str
    message: str
    wait_seconds: float | None = None
    call_id: str | None = None


def classify_work_error(error: BaseException) -> WorkDecision:
    seen = set()
    cause: BaseException | None = error
    message = enrichment_failure_message(error) or "Processing was interrupted. Saved work is preserved."
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, DictionaryLookupUnavailable):
            return WorkDecision("retry_at", "transient_error", "The dictionary service is temporarily unavailable. Saved practice is ready.")
        if isinstance(cause, QuotaUnavailable):
            return WorkDecision("retry_at", "provider_quota", "Waiting for provider capacity.", cause.wait_seconds)
        if isinstance(cause, ProviderBudgetExceeded):
            code = str(cause.details.get("code", "provider_budget"))
            if code in {"azure_uncertain_request", "uncertain_provider_request"}:
                return WorkDecision("unknown_outcome", code, message, call_id=str(cause.details["call_id"]) if "call_id" in cause.details else None)
            if code in {"input_size_limit", "provider_request_capacity", "provider_unavailable"}:
                return WorkDecision("blocked_configuration", code, message)
            reset = cause.details.get("reset_at")
            wait = max(1, float(reset) - utc_now().timestamp()) if isinstance(reset, (int, float)) and math.isfinite(reset) else None
            return WorkDecision("waiting_for_budget", code, message, wait)
        if isinstance(cause, DailyBudgetExceededError):
            now = utc_now()
            reset = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            return WorkDecision("waiting_for_budget", "daily_token_limit", message, (reset - now).total_seconds())
        if isinstance(cause, (TranslationNeedsReview, LearningQualityError, UnexpectedModelBehavior)):
            return WorkDecision("needs_review", "output_review", message)
        if isinstance(cause, ModelHTTPError):
            body = cause.body if isinstance(cause.body, dict) else {}
            policy = body.get("error", {})
            policy = policy if isinstance(policy, dict) else {}
            code = policy.get("code")
            if code:
                detail = {k: v for k, v in policy.items() if k in {"code", "call_id", "reset_at", "retry_after_seconds", "used", "pending", "required", "limit"} and isinstance(v, (str, int, float))}
                if code == "provider_quota":
                    delay = detail.get("retry_after_seconds", 60)
                    return WorkDecision("retry_at", code, message, float(delay) if isinstance(delay, (int, float)) else 60)
                return classify_work_error(ProviderBudgetExceeded("Policy", code=str(detail.pop("code")), **detail))
            if cause.status_code == 429:
                return WorkDecision("retry_at", "provider_quota", message, 60)
            if cause.status_code in {401, 403, 404}:
                return WorkDecision("blocked_configuration", "provider_configuration", message)
            if cause.status_code == 402:
                return WorkDecision("waiting_for_budget", "provider_billing", message)
            if 400 <= cause.status_code < 500 and cause.status_code != 408:
                return WorkDecision("needs_review", "invalid_request", message)
        if isinstance(cause, MissingLanguageModelError):
            return WorkDecision("blocked_configuration", "language_model", "The local language model is unavailable.")
        if isinstance(cause, ValueError):
            return WorkDecision("needs_review", "invalid_input", "Review this input or its language before resuming.")
        cause = cause.__cause__ or cause.__context__
    return WorkDecision("retry_at", "transient_error", message)
