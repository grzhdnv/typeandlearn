"""Opt-in Azure full-sentence NMT with locally derived German hints."""
import asyncio
import hashlib
import json
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic_ai.exceptions import ModelHTTPError

from core.llm_context import llm_check_active, llm_run_id, llm_capacity_wait
from core.settings import Settings
from models.cache import compute_translation_hash
from repositories.cache_repository import CacheRepository
from repositories.job_repository import LeaseLostError
from repositories.llm_log_repository import LlmLogRepository
from schemas.optional_hints import validate_translation_text
from schemas.quality import GENERATION_POLICY_VERSION
from schemas.texts import SentenceTranslation
from services.azure_alignment import make_hints, TranslationNeedsReview
from services.german_chunks import GermanChunker
from services.provider_governor import ProviderGovernor, QuotaUnavailable


class AzureTranslationService:
    model_name = "azure:general"
    supports_sentence_batches = False
    usage_recorded_at_transport = True
    RAW_CACHE_VERSION = "azure-general-de-en-v1"

    def __init__(self, settings: Settings, governor: ProviderGovernor, cache: CacheRepository,
                 *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings, self.governor, self.cache = settings, governor, cache
        self.audit = LlmLogRepository(governor.engine)
        self.transport = transport
        self.chunker = GermanChunker()
        self.is_configured = bool(settings.azure_translator_key.get_secret_value() and settings.azure_translator_region)
        endpoint = settings.azure_translator_endpoint.rstrip("/")
        url = urlsplit(endpoint)
        if url.scheme != "https" or not (url.hostname or "").endswith(".microsofttranslator.com") or url.username or url.password or url.query or url.fragment or url.port or url.path:
            raise ValueError("Unsupported Azure translation endpoint")
        self.endpoint = endpoint

    async def _translate(self, source: str, owner: str) -> tuple[str, str]:
        key = compute_translation_hash(source, "", "")
        if len(source) > self.settings.azure_request_character_limit:
            raise ValueError("This sentence exceeds the Azure request character limit")
        check_active = llm_check_active.get()
        callback = llm_capacity_wait.get()
        params = {"api-version": "3.0", "from": "de", "to": "en", "textType": "plain", "includeAlignment": "true"}
        body = [{"Text": source}]
        request_hash = hashlib.sha256(json.dumps({"params": params, "body": body}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        deadline = time.monotonic() + 60
        waiting = False
        try:
            while True:
                if check_active:
                    await asyncio.to_thread(check_active)
                cached = await asyncio.to_thread(self.cache.get_translation, "German", "English", key, self.RAW_CACHE_VERSION)
                if cached and isinstance(cached.translation_hints, dict) and cached.translation_hints.get("raw_nmt") is True:
                    validate_translation_text(source, cached.translation)
                    projection = cached.translation_hints.get("alignment")
                    if isinstance(projection, str):
                        return cached.translation, projection
                if not self.is_configured:
                    raise ValueError("Configure the Azure Translator key and region to translate German texts")
                try:
                    call_id = await asyncio.to_thread(self.governor.reserve_characters, owner, len(source), request_hash)
                    break
                except QuotaUnavailable as error:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Azure request capacity remains unavailable; saved translations are preserved") from error
                    if callback and not waiting:
                        await asyncio.to_thread(callback, True)
                        waiting = True
                    await asyncio.sleep(min(1, error.wait_seconds))
        finally:
            if callback and waiting:
                await asyncio.to_thread(callback, False)
        log_id = ""
        status = None
        response_text = None
        metered = None
        retry_after = 1.0
        error_type = None
        start = time.monotonic()
        try:
            log_id = await asyncio.to_thread(self.audit.start, owner, "translation_aligned", "azure", "general",
                json.dumps({"params": params, "body": body}, ensure_ascii=False))
            if not log_id:
                raise LeaseLostError("Source was deleted before translation")
            await asyncio.to_thread(self.audit.attach_call, log_id, call_id)
            async with httpx.AsyncClient(timeout=45, follow_redirects=False,
                    transport=self.transport or httpx.AsyncHTTPTransport(retries=0)) as client:
                response = await client.post(self.endpoint + "/translate", params=params,
                    headers={"Ocp-Apim-Subscription-Key": self.settings.azure_translator_key.get_secret_value(),
                             "Ocp-Apim-Subscription-Region": self.settings.azure_translator_region}, json=body)
            status, response_text = response.status_code, response.text
            meter = response.headers.get("X-metered-usage", "")
            metered = int(meter) if meter.isdigit() else None
            try:
                retry_after = float(response.headers.get("Retry-After", "1"))
            except ValueError:
                retry_after = 1.0
            if status != 200:
                # Never include credential-bearing headers, raw provider errors or response bodies.
                raise ModelHTTPError(status_code=status, model_name="azure:general", body={"error": {"message": "Azure translation request rejected"}})
            raw = response.json()
            if not isinstance(raw, list) or len(raw) != 1:
                raise ValueError("Azure returned an incomplete sentence translation")
            translations = raw[0].get("translations", [])
            if len(translations) != 1 or translations[0].get("to") != "en":
                raise ValueError("Azure returned an unexpected target language")
            translated = translations[0].get("text")
            if not isinstance(translated, str):
                raise ValueError("Azure returned no translation text")
            translated = validate_translation_text(source, translated)
            alignment = translations[0].get("alignment") or {}
            projection = alignment.get("proj", "") if isinstance(alignment, dict) else ""
            if not isinstance(projection, str):
                projection = ""
            if check_active:
                await asyncio.to_thread(check_active)
            # Preserve the raw successful NMT response independently of the chunk-rule version.
            # Rechecking an idiom/changed grouping never requires another translation call.
            await asyncio.to_thread(self.cache.store_translation, "German", "English", key, translated,
                {"raw_nmt": True, "alignment": projection}, self.RAW_CACHE_VERSION)
            return translated, projection
        except BaseException as error:
            error_type = type(error).__name__
            raise
        finally:
            await asyncio.shield(asyncio.to_thread(self.governor.finish_characters, call_id, status, metered, retry_after))
            if log_id:
                await asyncio.shield(asyncio.to_thread(self.audit.finish, log_id, status, response_text,
                    round((time.monotonic() - start) * 1000), error_type))

    async def translate_text_async(self, title: str, context: str, target_sentence: str,
                                   owner_id: str = "owner_local_default", source_language: str = "German") -> SentenceTranslation:
        if source_language.strip().lower() not in {"german", "de"}:
            raise ValueError("The Azure chunk pipeline currently supports German source text")
        token = llm_run_id.set(llm_run_id.get() or uuid4().hex)
        try:
            # Separate parser pipeline; never change stored sentence boundaries.
            packet = await asyncio.to_thread(self.chunker.parse, target_sentence)
            translated, projection = await self._translate(target_sentence, owner_id)
            try:
                hints, mode = await asyncio.to_thread(make_hints, packet, translated, projection)
            except TranslationNeedsReview:
                raise
            except ValueError:
                # A good translation stays usable when alignment metadata is malformed.
                hints, mode = await asyncio.to_thread(make_hints, packet, translated, "")
            result = SentenceTranslation(translation=translated, translation_hints=hints)
            setattr(result, "provider", "azure")
            setattr(result, "model", "general")
            setattr(result, "quality_policy", GENERATION_POLICY_VERSION)
            setattr(result, "annotation_mode", mode)
            setattr(result, "chunker_version", self.chunker.version)
            return result
        finally:
            llm_run_id.reset(token)

    async def generate_hints_async(self, source: str, translation: str, language: str, owner_id: str) -> list:
        result = await self.translate_text_async("", "", source, owner_id, language)
        if result.translation != translation:
            raise TranslationNeedsReview("Saved translation differs from Azure; review it before replacing its hints")
        return result.translation_hints
