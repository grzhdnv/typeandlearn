"""Tests for deployment security guards: JWT secret validation, Cloudflare Access, CORS, and /metrics auth."""

from datetime import datetime, timedelta, timezone
import pathlib
import sys
import unittest
from unittest import mock

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "apps/backend"))

from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import jwt  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from app import create_app  # noqa: E402
from core import auth as auth_module  # noqa: E402
from core.settings import DEFAULT_DEV_JWT_SECRET, Settings  # noqa: E402

TEST_TEAM_HOST = "team.localhost"
TEST_TEAM_ISSUER = "https://" + TEST_TEAM_HOST
TEST_OTHER_ISSUER = "https://" + "other.localhost"


def _make_rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


def _sign_cf_token(
    private_key,
    *,
    sub: str | None = "cf-user-123",
    email: str | None = "friend@localhost",
    aud: str = "cf-aud-tag-123",
    iss: str = TEST_TEAM_ISSUER,
    expires_delta: timedelta = timedelta(hours=1),
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, object] = {
        "aud": [aud],
        "iss": iss,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    if sub is not None:
        payload["sub"] = sub
    if email is not None:
        payload["email"] = email
    return jwt.encode(payload, private_key, algorithm="RS256")


class TestDeploymentSecurity(unittest.TestCase):
    """Verify production/deployment safety guards in the FastAPI application factory."""

    def test_jwt_mode_rejects_default_dev_secret(self):
        cfg = Settings(
            auth_mode="jwt",
            jwt_secret=DEFAULT_DEV_JWT_SECRET,
            embedded_worker_enabled=False,
        )
        with self.assertRaises(RuntimeError):
            create_app(custom_settings=cfg)

    def test_production_environment_rejects_local_and_unknown_auth_modes(self):
        import os
        from pydantic import ValidationError

        # Even with a strong JWT_SECRET, AUTH_MODE=local must be rejected in production.
        cfg_local = Settings(
            environment="production",
            auth_mode="local",
            jwt_secret="a-strong-unique-production-secret-key",
            embedded_worker_enabled=False,
        )
        with self.assertRaises(RuntimeError):
            create_app(custom_settings=cfg_local)

        with self.assertRaises(ValidationError):
            Settings(auth_mode="cloudflare")  # type: ignore[arg-type]

        with mock.patch.dict(os.environ, {"AUTH_MODE": "cloudflare", "ENVIRONMENT": "production"}):
            with self.assertRaises(ValidationError):
                Settings()

        cfg_short = Settings(
            environment="production",
            auth_mode="jwt",
            jwt_secret="too-short",
            embedded_worker_enabled=False,
        )
        with self.assertRaises(RuntimeError):
            create_app(custom_settings=cfg_short)

    def test_production_jwt_uses_app_settings_not_module_settings(self):
        custom_secret = "app-specific-production-secret-key-999"
        cfg = Settings(
            environment="production",
            auth_mode="jwt",
            jwt_secret=custom_secret,
            jwt_audience="tal-prod-aud",
            jwt_issuer="tal-prod-iss",
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))
        self.assertEqual(client.get("/healthz").status_code, 200)

        # Token signed with module-level default secret must be rejected.
        default_token = auth_module.create_access_token(
            subject="wrong_key_user",
            secret=DEFAULT_DEV_JWT_SECRET,
            audience="tal-prod-aud",
            issuer="tal-prod-iss",
        )
        self.assertEqual(
            client.get("/auth/me", headers={"Authorization": f"Bearer {default_token}"}).status_code,
            401,
        )

        # Token with wrong audience must be rejected.
        wrong_aud = auth_module.create_access_token(
            subject="user_a",
            secret=custom_secret,
            audience="other-aud",
            issuer="tal-prod-iss",
        )
        self.assertEqual(
            client.get("/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code,
            401,
        )

        # Token matching app secret, aud, and iss must succeed.
        valid_token = auth_module.create_access_token(
            subject="prod_jwt_user",
            secret=custom_secret,
            audience="tal-prod-aud",
            issuer="tal-prod-iss",
        )
        res = client.get("/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json(),
            {
                "owner_id": "prod_jwt_user",
                "auth_mode": "jwt",
                "authenticated": True,
            },
        )

    def test_openrouter_rpd_allows_zero_and_rejects_negative(self):
        import os
        from pydantic import ValidationError

        self.assertEqual(Settings(openrouter_rpd=0).openrouter_rpd, 0)
        self.assertEqual(Settings(openrouter_rpd=40).openrouter_rpd, 40)
        with self.assertRaises(ValidationError):
            Settings(openrouter_rpd=-1)

        with mock.patch.dict(os.environ, {"OPENROUTER_RPD": "0"}):
            self.assertEqual(Settings().openrouter_rpd, 0)
        with mock.patch.dict(os.environ, {"OPENROUTER_RPD": "-1"}):
            with self.assertRaises(ValidationError):
                Settings()

    def test_cloudflare_access_startup_validation(self):
        with self.assertRaises(RuntimeError):
            create_app(
                custom_settings=Settings(
                    environment="production",
                    auth_mode="cloudflare_access",
                    cf_access_team_domain="",
                    cf_access_audience="cf-aud-tag-123",
                    embedded_worker_enabled=False,
                )
            )

        with self.assertRaises(RuntimeError):
            create_app(
                custom_settings=Settings(
                    environment="production",
                    auth_mode="cloudflare_access",
                    cf_access_team_domain=TEST_TEAM_HOST,
                    cf_access_audience="",
                    embedded_worker_enabled=False,
                )
            )

        cfg_ok = Settings(
            environment="production",
            auth_mode="cloudflare_access",
            cf_access_team_domain=TEST_TEAM_HOST,
            cf_access_audience="cf-aud-tag-123",
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg_ok)))
        self.assertEqual(client.get("/healthz").status_code, 200)

    def test_cloudflare_access_valid_and_invalid_tokens(self):
        private_key, public_key = _make_rsa_keypair()
        other_private_key, _ = _make_rsa_keypair()
        cfg = Settings(
            environment="production",
            auth_mode="cloudflare_access",
            cf_access_team_domain=TEST_TEAM_HOST,
            cf_access_audience="cf-aud-tag-123",
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))

        # Missing header or X-Owner-Id spoof must fail with 401
        self.assertEqual(client.get("/auth/me").status_code, 401)
        self.assertEqual(
            client.get("/auth/me", headers={"X-Owner-Id": "spoofed_user"}).status_code,
            401,
        )

        with mock.patch.object(auth_module, "_get_cf_signing_key", return_value=public_key):
            valid_token = _sign_cf_token(private_key, sub="cf_sub_42")
            res = client.get(
                "/auth/me",
                headers={"Cf-Access-Jwt-Assertion": valid_token},
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(
                res.json(),
                {
                    "owner_id": "cf_sub_42",
                    "auth_mode": "cloudflare_access",
                    "authenticated": True,
                },
            )

            # Wrong signature
            bad_sig = _sign_cf_token(other_private_key, sub="cf_sub_42")
            self.assertEqual(
                client.get("/auth/me", headers={"Cf-Access-Jwt-Assertion": bad_sig}).status_code,
                401,
            )

            # Wrong audience
            bad_aud = _sign_cf_token(private_key, aud="wrong-aud")
            self.assertEqual(
                client.get("/auth/me", headers={"Cf-Access-Jwt-Assertion": bad_aud}).status_code,
                401,
            )

            # Wrong issuer
            bad_iss = _sign_cf_token(private_key, iss=TEST_OTHER_ISSUER)
            self.assertEqual(
                client.get("/auth/me", headers={"Cf-Access-Jwt-Assertion": bad_iss}).status_code,
                401,
            )

            # Expired token
            expired = _sign_cf_token(private_key, expires_delta=timedelta(seconds=-30))
            self.assertEqual(
                client.get("/auth/me", headers={"Cf-Access-Jwt-Assertion": expired}).status_code,
                401,
            )

    def test_cloudflare_access_isolates_libraries_between_users(self):
        private_key, public_key = _make_rsa_keypair()
        cfg = Settings(
            environment="production",
            auth_mode="cloudflare_access",
            cf_access_team_domain=TEST_TEAM_HOST,
            cf_access_audience="cf-aud-tag-123",
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))
        token_a = _sign_cf_token(private_key, sub="cf_isolated_user_a")
        token_b = _sign_cf_token(private_key, sub="cf_isolated_user_b")

        with mock.patch.object(auth_module, "_get_cf_signing_key", return_value=public_key):
            created = client.post(
                "/texts",
                headers={"Cf-Access-Jwt-Assertion": token_a},
                json={"text": "Hallo Welt.", "language": "German", "title": "User A Private Text"},
            )
            self.assertEqual(created.status_code, 200)
            text_id = created.json()["id"]
            try:
                res_a = client.get(f"/texts/{text_id}", headers={"Cf-Access-Jwt-Assertion": token_a})
                self.assertEqual(res_a.status_code, 200)

                res_b = client.get(f"/texts/{text_id}", headers={"Cf-Access-Jwt-Assertion": token_b})
                self.assertEqual(res_b.status_code, 404)
            finally:
                client.delete(f"/texts/{text_id}", headers={"Cf-Access-Jwt-Assertion": token_a})

    def test_metrics_requires_token_when_configured(self):
        cfg = Settings(
            metrics_auth_token=SecretStr("scrape-secret-12345"),
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))

        self.assertEqual(client.get("/metrics").status_code, 401)
        self.assertEqual(
            client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code,
            401,
        )
        res = client.get(
            "/metrics",
            headers={"Authorization": "Bearer scrape-secret-12345"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("typeandlearn_app_info", res.text)

    def test_metrics_blocked_in_production_without_token(self):
        cfg = Settings(
            environment="production",
            auth_mode="jwt",
            jwt_secret="a-strong-unique-production-secret-key",
            metrics_auth_token=SecretStr(""),
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))
        res = client.get("/metrics")
        self.assertEqual(res.status_code, 403)

    def test_cors_middleware_allows_configured_origin_only(self):
        cfg = Settings(
            cors_origins=["http://localhost:3000"],
            embedded_worker_enabled=False,
        )
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))

        allowed = client.get(
            "/healthz",
            headers={"Origin": "http://localhost:3000"},
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(
            allowed.headers.get("access-control-allow-origin"),
            "http://localhost:3000",
        )

        disallowed = client.get(
            "/healthz",
            headers={"Origin": "http://localhost:4000"},
        )
        self.assertEqual(disallowed.status_code, 200)
        self.assertIsNone(disallowed.headers.get("access-control-allow-origin"))

    def test_runtime_unsupported_auth_mode_returns_503_even_with_credentials(self):
        cfg = Settings(embedded_worker_enabled=False)
        client = self.enterContext(TestClient(create_app(custom_settings=cfg)))
        cfg.auth_mode = "unsupported"  # type: ignore[assignment]

        valid_token = auth_module.create_access_token(subject="should_not_pass")
        self.assertEqual(client.get("/auth/me").status_code, 503)
        self.assertEqual(
            client.get("/auth/me", headers={"Authorization": f"Bearer {valid_token}"}).status_code,
            503,
        )
        self.assertEqual(
            client.get("/auth/me", headers={"X-Owner-Id": "should_not_pass"}).status_code,
            503,
        )


if __name__ == "__main__":
    unittest.main()
