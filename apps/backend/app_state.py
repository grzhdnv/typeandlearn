"""Application-level dependency wiring."""

from core.database import engine
from core.settings import settings
from repositories.analytics_repository import AnalyticsRepository
from repositories.cache_repository import CacheRepository
from repositories.job_repository import JobRepository
from repositories.text_repository import TextRepository
from services.analytics_service import AnalyticsService
from services.azure_translation_service import AzureTranslationService
from services.dictionary_service import DictionaryService
from services.llm_service import LlmService
from services.provider_governor import ProviderGovernor
from services.preprocessing_service import PreprocessingService
from services.spacy_cache import shared_spacy_cache
from services.text_service import TextService
from services.vocabulary_service import VocabularyService

text_repository = TextRepository(engine)
cache_repository = CacheRepository(engine)
job_repository = JobRepository(engine)
analytics_repository = AnalyticsRepository(engine)

provider_governor = ProviderGovernor(engine, settings)

llm_service = LlmService(
    str(settings.translation_prompt_file),
    str(settings.practice_prompt_file),
    settings.model_name,
    settings.structured_model_name,
    settings.fallback_models,
    governor=provider_governor,
)

if settings.jev_hint_review_enabled:
    from services.jev_hints import JevHintReviewer
    from repositories.llm_log_repository import LlmLogRepository
    if not settings.typesafe_api_key.get_secret_value():
        raise ValueError("JEV_HINT_REVIEW_ENABLED requires TYPESAFE_API_KEY")
    llm_service.hint_reviewer = JevHintReviewer(
        settings.typesafe_api_key,
        settings.jev_hint_min_adequacy,
        audit=LlmLogRepository(engine),
        governor=provider_governor,
    )

azure_translation_service = (AzureTranslationService(settings, provider_governor, cache_repository)
                             if settings.translation_provider == "azure" else None)
llm_service.translation_engine = azure_translation_service

text_service = TextService(
    repository=text_repository,
    llm=llm_service,
    preprocessing=PreprocessingService(shared_spacy_cache),
    dictionary=DictionaryService(),
    job_repository=job_repository,
    cache_repository=cache_repository,
    daily_token_limit=settings.daily_token_limit,
    prompt_version=settings.prompt_version,
    translation_concurrency=settings.translation_concurrency,
    translation_engine=azure_translation_service,
)

analytics_service = AnalyticsService(
    analytics_repo=analytics_repository,
    text_repo=text_repository,
)


vocabulary_service = VocabularyService(text_repository, DictionaryService())
