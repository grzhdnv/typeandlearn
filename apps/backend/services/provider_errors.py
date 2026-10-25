"""Known provider output failures; no message matching or source-text inspection."""


def is_structured_output_failure(status_code: int | None, body: object) -> bool:
    if status_code != 400 or not isinstance(body, dict):
        return False
    error = body.get("error", body)
    return isinstance(error, dict) and error.get("code") == "json_validate_failed"
