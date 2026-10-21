"""Failure explanations disclose only safe categories and numeric policy details."""

import pathlib
import sys
import unittest

from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

from services.enrichment_errors import enrichment_failure_message
from services.provider_governor import ProviderBudgetExceeded


class EnrichmentErrorTests(unittest.TestCase):
    def test_untrusted_provider_errors_do_not_expose_content_or_credentials(self):
        for status, expected in ((401, "credentials"), (403, "permissions"), (402, "billing"),
                                 (429, "rate-limited"), (503, "temporarily unavailable"), (400, "configuration")):
            with self.subTest(status=status):
                error = ModelHTTPError(status_code=status, model_name="test", body={"error": {
                    "message": "PRIVATE source and secret-key", "code": "daily_token_limit",
                }})
                message = enrichment_failure_message(error)
                assert message is not None
                self.assertIn(expected, message)
                self.assertNotIn("PRIVATE", message)
                self.assertNotIn("secret-key", message)
                self.assertNotIn("daily AI", message)

    def test_wrapped_errors_and_exhausted_validation_have_safe_explanations(self):
        budget = ProviderBudgetExceeded("PRIVATE detail", code="daily_token_limit", used=45566,
                                        pending=0, required=6000, limit=50000, reset_at=1792627200)
        wrapper = RuntimeError("PRIVATE wrapper")
        wrapper.__cause__ = budget
        message = enrichment_failure_message(wrapper)
        assert message is not None
        self.assertIn("45,566", message)
        self.assertIn("6,000", message)
        self.assertIn("2026-10-22 00:00 UTC", message)
        self.assertNotIn("PRIVATE", message)
        validation = enrichment_failure_message(UnexpectedModelBehavior("PRIVATE response"))
        assert validation is not None
        self.assertIn("word-hint validation", validation)
        self.assertNotIn("PRIVATE", validation)
        self.assertIsNone(enrichment_failure_message(ValueError("PRIVATE unknown error")))

    def test_local_quota_and_spending_windows_are_distinguished(self):
        quota = ModelHTTPError(status_code=429, model_name="test", body={"error": {
            "type": "typeandlearn_policy", "code": "provider_quota", "retry_after_seconds": 90,
        }})
        self.assertIn("90 seconds", enrichment_failure_message(quota) or "")
        for code, expected in (("deepseek_daily_limit", "daily"), ("deepseek_monthly_limit", "monthly")):
            error = ProviderBudgetExceeded("PRIVATE", code=code)
            self.assertIn(expected + " spending", enrichment_failure_message(error) or "")
        malformed = ModelHTTPError(status_code=402, model_name="test", body={"error": {
            "type": "typeandlearn_policy", "code": [], "message": "PRIVATE",
        }})
        self.assertIn("billing", enrichment_failure_message(malformed) or "")
