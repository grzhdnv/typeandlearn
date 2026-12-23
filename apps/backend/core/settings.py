import json
import os
from pathlib import Path
from typing import Literal, cast

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr

load_dotenv()

DEFAULT_DEV_JWT_SECRET = "typeandlearn-default-jwt-secret-dev"


def _parse_str_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(m).strip() for m in parsed if str(m).strip()]
    except Exception:
        pass
    return [m.strip() for m in raw.split(",") if m.strip()]


def _get_fallback_models() -> list[str]:
    return _parse_str_list(os.getenv("FALLBACK_MODELS"))


def _get_cors_origins() -> list[str]:
    return _parse_str_list(os.getenv("CORS_ORIGINS"))


class Settings(BaseModel):
    """Strongly typed configuration values for backend services."""

    typesafe_api_key: SecretStr = Field(default_factory=lambda: SecretStr(os.getenv("TYPESAFE_API_KEY", "")))
    jev_hint_review_enabled: bool = Field(default_factory=lambda: os.getenv("JEV_HINT_REVIEW_ENABLED", "false").lower() in {"1", "true", "yes"})
    jev_hint_min_adequacy: float = Field(default_factory=lambda: float(os.getenv("JEV_HINT_MIN_ADEQUACY", "0.70")), ge=0, le=1)
    translation_provider: Literal["llm", "azure"] = Field(default_factory=lambda: cast(Literal["llm", "azure"], os.getenv("TRANSLATION_PROVIDER", "llm")), validate_default=True)
    azure_translator_key: SecretStr = Field(default_factory=lambda: SecretStr(os.getenv("AZURE_TRANSLATOR_KEY", "")))
    azure_translator_region: str = Field(default_factory=lambda: os.getenv("AZURE_TRANSLATOR_REGION", ""))
    azure_translator_endpoint: str = Field(default_factory=lambda: os.getenv("AZURE_TRANSLATOR_ENDPOINT", "https://api.cognitive.microsofttranslator.com"))
    azure_monthly_character_limit: int = Field(default_factory=lambda: int(os.getenv("AZURE_MONTHLY_CHARACTER_LIMIT", "100000")), gt=0, le=2000000)
    azure_request_character_limit: int = Field(default_factory=lambda: int(os.getenv("AZURE_REQUEST_CHARACTER_LIMIT", "5000")), gt=0, le=5000)
    translation_prompt_file: Path = Path("apps/backend/prompts/annotate_sentence.md")
    practice_prompt_file: Path = Path("apps/backend/prompts/generate_practice.md")
    model_name: str = Field(
        default_factory=lambda: os.getenv("MODEL_NAME", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free")
    )
    structured_model_name: str = Field(
        default_factory=lambda: os.getenv("STRUCTURED_MODEL_NAME", os.getenv("MODEL_NAME", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"))
    )
    fallback_models: list[str] = Field(default_factory=_get_fallback_models)
    embedded_worker_enabled: bool = Field(
        default_factory=lambda: os.getenv("EMBEDDED_WORKER_ENABLED", "true").lower() in {"true", "1", "yes"}
    )
    daily_token_limit: int = Field(
        default_factory=lambda: int(os.getenv("DAILY_TOKEN_LIMIT", "50000")), ge=0
    )
    groq_rpm: int = Field(default_factory=lambda: int(os.getenv("GROQ_RPM", "24")), gt=0)
    groq_rpd: int = Field(default_factory=lambda: int(os.getenv("GROQ_RPD", "800")), gt=0)
    groq_tpm: int = Field(default_factory=lambda: int(os.getenv("GROQ_TPM", "8000")), gt=0)
    groq_tpd: int = Field(default_factory=lambda: int(os.getenv("GROQ_TPD", "160000")), gt=0)
    groq_max_wait_seconds: float = Field(default_factory=lambda: float(os.getenv("GROQ_MAX_WAIT_SECONDS", "120")), ge=0)
    openrouter_rpm: int = Field(default_factory=lambda: int(os.getenv("OPENROUTER_RPM", "16")), gt=0)
    openrouter_rpd: int = Field(default_factory=lambda: int(os.getenv("OPENROUTER_RPD", "40")), ge=0, validate_default=True)
    openrouter_max_wait_seconds: float = Field(default_factory=lambda: float(os.getenv("OPENROUTER_MAX_WAIT_SECONDS", "10")), ge=0)
    llm_max_output_tokens: int = Field(default_factory=lambda: int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "2048")), gt=0)
    llm_annotation_max_output_tokens: int = Field(default_factory=lambda: int(os.getenv("LLM_ANNOTATION_MAX_OUTPUT_TOKENS", "8192")), gt=0)
    llm_practice_max_output_tokens: int = Field(default_factory=lambda: int(os.getenv("LLM_PRACTICE_MAX_OUTPUT_TOKENS", "4096")), gt=0)
    translation_concurrency: int = Field(
        default_factory=lambda: int(os.getenv("TRANSLATION_CONCURRENCY", "3")), ge=1, le=15
    )
    translation_batch_input_tokens: int = Field(
        default_factory=lambda: int(os.getenv("TRANSLATION_BATCH_INPUT_TOKENS", "6000")), ge=2000
    )
    llm_max_request_bytes: int = Field(default_factory=lambda: int(os.getenv("LLM_MAX_REQUEST_BYTES", "32000")), gt=0)
    deepseek_daily_usd: float = Field(default_factory=lambda: float(os.getenv("DEEPSEEK_DAILY_USD", "0.50")), ge=0)
    deepseek_monthly_usd: float = Field(default_factory=lambda: float(os.getenv("DEEPSEEK_MONTHLY_USD", "5")), ge=0)
    deepseek_input_usd_per_mtok: float = Field(default_factory=lambda: float(os.getenv("DEEPSEEK_INPUT_USD_PER_MTOK", "0.30")), ge=0)
    deepseek_cached_input_usd_per_mtok: float = Field(default_factory=lambda: float(os.getenv("DEEPSEEK_CACHED_INPUT_USD_PER_MTOK", "0.006")), ge=0)
    deepseek_output_usd_per_mtok: float = Field(default_factory=lambda: float(os.getenv("DEEPSEEK_OUTPUT_USD_PER_MTOK", "1.20")), ge=0)
    prompt_version: str = Field(
        default_factory=lambda: os.getenv("PROMPT_VERSION", "v15-source-spans")
    )
    auth_mode: Literal["local", "jwt", "cloudflare_access"] = Field(
        default_factory=lambda: cast(
            Literal["local", "jwt", "cloudflare_access"],
            os.getenv("AUTH_MODE", "local").strip().lower(),
        ),
        validate_default=True,
    )
    jwt_secret: str = Field(
        default_factory=lambda: os.getenv("JWT_SECRET", DEFAULT_DEV_JWT_SECRET)
    )
    jwt_algorithm: str = Field(
        default_factory=lambda: os.getenv("JWT_ALGORITHM", "HS256")
    )
    jwt_audience: str | None = Field(
        default_factory=lambda: os.getenv("JWT_AUDIENCE")
    )
    jwt_issuer: str | None = Field(
        default_factory=lambda: os.getenv("JWT_ISSUER")
    )
    cf_access_team_domain: str = Field(
        default_factory=lambda: os.getenv("CF_ACCESS_TEAM_DOMAIN", "").strip()
    )
    cf_access_audience: str = Field(
        default_factory=lambda: os.getenv("CF_ACCESS_AUDIENCE", "").strip()
    )
    cors_origins: list[str] = Field(default_factory=_get_cors_origins)
    metrics_auth_token: SecretStr = Field(
        default_factory=lambda: SecretStr(os.getenv("METRICS_AUTH_TOKEN", ""))
    )
    log_format: str = Field(
        default_factory=lambda: os.getenv("LOG_FORMAT", "json").lower()
    )
    log_level: str = Field(
        default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper()
    )
    environment: str = Field(
        default_factory=lambda: os.getenv("ENVIRONMENT", "development").lower()
    )
    service_name: str = Field(
        default_factory=lambda: os.getenv("SERVICE_NAME", "typeandlearn-api")
    )

    def normalized_cf_access_team_domain(self) -> str:
        """Return canonical https://<team>.cloudflareaccess.com URL without trailing slash."""
        raw = self.cf_access_team_domain.strip().rstrip("/")
        if not raw:
            return ""
        if raw.startswith("http://"):
            return ""
        if not raw.startswith("https://"):
            raw = f"https://{raw}"
        return raw

    def validate_deployment_security(self) -> None:
        """Fail fast if production or authenticated modes lack required security configuration."""
        if self.auth_mode not in {"local", "jwt", "cloudflare_access"}:
            raise RuntimeError(
                f"Unsupported AUTH_MODE={self.auth_mode!r}. Expected 'local', 'jwt', or 'cloudflare_access'."
            )

        if self.environment == "production" and self.auth_mode == "local":
            raise RuntimeError(
                "AUTH_MODE=local is not allowed when ENVIRONMENT=production. "
                "Configure AUTH_MODE=cloudflare_access or AUTH_MODE=jwt."
            )

        if self.auth_mode == "cloudflare_access":
            if not self.normalized_cf_access_team_domain():
                raise RuntimeError(
                    "CF_ACCESS_TEAM_DOMAIN must be set to a valid HTTPS domain when AUTH_MODE=cloudflare_access."
                )
            if not self.cf_access_audience.strip():
                raise RuntimeError(
                    "CF_ACCESS_AUDIENCE must be set to your Cloudflare Access application AUD tag "
                    "when AUTH_MODE=cloudflare_access."
                )
            return

        if self.auth_mode == "jwt":
            secret = self.jwt_secret.strip()
            if not secret or secret == DEFAULT_DEV_JWT_SECRET or len(secret) < 16:
                raise RuntimeError(
                    "Insecure JWT_SECRET: configure a unique secret of at least 16 characters "
                    "when AUTH_MODE=jwt."
                )


settings = Settings()
