import json
import os
from pathlib import Path
from typing import Literal, cast

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr

load_dotenv()


def _get_fallback_models() -> list[str]:
    raw = os.getenv("FALLBACK_MODELS")
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(m) for m in parsed]
    except Exception:
        pass
    return [m.strip() for m in raw.split(",") if m.strip()]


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
    openrouter_rpd: int = Field(default_factory=lambda: int(os.getenv("OPENROUTER_RPD", "40")), ge=0)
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
    auth_mode: str = Field(
        default_factory=lambda: os.getenv("AUTH_MODE", "local").lower()
    )
    jwt_secret: str = Field(
        default_factory=lambda: os.getenv(
            "JWT_SECRET", "typeandlearn-default-jwt-secret-dev"
        )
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



settings = Settings()
