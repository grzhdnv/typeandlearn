"""Explicit opt-in for billable synthetic evaluation; app spend caps still apply."""


def require_paid_opt_in(model: str, allow_paid: bool) -> None:
    if model.startswith("deepseek:") and not allow_paid:
        raise ValueError("DeepSeek evaluation requires --allow-paid and uses configured spend caps")
