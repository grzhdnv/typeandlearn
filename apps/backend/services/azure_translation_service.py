"""Azure sentence translation; raw alignment is evidence, never a teaching hint."""
import asyncio
import hashlib
import json
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic_ai.exceptions import ModelHTTPError

from core.work_context import defer_capacity
from core.llm_context import llm_check_active, llm_run_id, llm_capacity_wait
from core.settings import Settings
from models.cache import compute_translation_hash
from repositories.cache_repository import CacheRepository
from repositories.job_repository import LeaseLostError
from repositories.llm_log_repository import LlmLogRepository
from schemas.optional_hints import validate_translation_text
from schemas.quality import GENERATION_POLICY_VERSION
from schemas.texts import SentenceTranslation, AlignmentMetadata, HintGroup
from services.azure_alignment import make_hints, TranslationNeedsReview, alignment_links
from services.hint_validation import source_tokens
from services.german_chunks import GermanChunker
from services.spacy_cache import shared_spacy_cache
from services.provider_governor import ProviderGovernor, ProviderBudgetExceeded, QuotaUnavailable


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
        self.chunker = GermanChunker(shared_spacy_cache)
        self.is_configured = bool(settings.azure_translator_key.get_secret_value() and settings.azure_translator_region)
        endpoint = settings.azure_translator_endpoint.rstrip("/")
        url = urlsplit(endpoint)
        if url.scheme != "https" or not (url.hostname or "").endswith(".microsofttranslator.com") or url.username or url.password or url.query or url.fragment or url.port or url.path:
            raise ValueError("Unsupported Azure translation endpoint")
        self.endpoint = endpoint

    async def _translate(self, source: str, owner: str) -> tuple[str, str]:
        key = compute_translation_hash(source, "", "")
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
                if len(source) > self.settings.azure_request_character_limit:
                    raise ProviderBudgetExceeded("Azure sentence limit exceeded", code="provider_request_capacity")
                if not self.is_configured:
                    raise ProviderBudgetExceeded("Configure the Azure Translator key and region", code="provider_unavailable")
                try:
                    call_id = await asyncio.to_thread(self.governor.reserve_characters, owner, len(source), request_hash)
                    break
                except QuotaUnavailable as error:
                    if defer_capacity.get():
                        raise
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
            # A peer may have cached a response between our cache read and admission.
            # This reservation has never dispatched; uncertain calls remain untouched.
            cached = await asyncio.to_thread(self.cache.get_translation, "German", "English", key, self.RAW_CACHE_VERSION)
            if cached and isinstance(cached.translation_hints, dict) and cached.translation_hints.get("raw_nmt") is True:
                projection = cached.translation_hints.get("alignment")
                if isinstance(projection, str):
                    translated = validate_translation_text(source, cached.translation)
                    await asyncio.to_thread(self.governor.cancel_undispatched_characters, call_id)
                    return translated, projection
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
            translated, projection = await self._translate(target_sentence, owner_id)
            metadata = AlignmentMetadata(mode="unavailable", derivation_version=self.chunker.version + ":evidence-v1",
                                         raw_projection=projection)
            hints = [HintGroup(words=[word], hint="", available=False, source_indices=[i])
                     for i, word in enumerate(source_tokens(target_sentence))]
            mode = "unavailable"
            if any(ord(c) > 0xFFFF for c in target_sentence + translated):
                metadata.review_reason = "unsupported_unicode_offsets"
            else:
                metadata.offset_unit = "unicode_codepoint_bmp"
                try:
                    packet = await asyncio.to_thread(self.chunker.parse, target_sentence)
                    links = alignment_links(target_sentence, translated, projection)
                    metadata.source_coverage = self._coverage(target_sentence, [(a, b) for a, b, _, _ in links])
                    metadata.target_coverage = self._coverage(translated, [(c, d) for _, _, c, d in links])
                    hints, mode = await asyncio.to_thread(make_hints, packet, translated, projection)
                    metadata.review_reason = ("missing_alignment" if not projection else
                                              "incomplete_provider_links" if mode != "aligned" else None)
                except (TranslationNeedsReview, LeaseLostError):
                    # Suspected bad translation remains a review candidate, never usable content.
                    raise
                except Exception:
                    # Local parser/model/derivation failure must not discard valid NMT.
                    metadata.review_reason = "alignment_derivation_failed"
            metadata = AlignmentMetadata.model_validate({**metadata.model_dump(), "mode": mode})
            # Provider links may be structurally valid yet semantically wrong. Keep the
            # evidence, but let the independent semantic hint job teach the sentence.
            metadata.mode = "unavailable"
            if metadata.review_reason is None or metadata.review_reason == "incomplete_provider_links":
                metadata.review_reason = "semantic_hints_pending"
            result = SentenceTranslation(translation=translated, translation_hints=[],
                                         alignment_metadata=metadata)
            setattr(result, "provider", "azure")
            setattr(result, "model", "general")
            setattr(result, "quality_policy", GENERATION_POLICY_VERSION)
            setattr(result, "annotation_mode", "unavailable")
            setattr(result, "chunker_version", self.chunker.version)
            return result
        finally:
            llm_run_id.reset(token)

    @staticmethod
    def _coverage(text: str, ranges: list[tuple[int, int]]) -> float:
        positions = {i for i, char in enumerate(text) if char.isalnum()}
        covered = {i for a, b in ranges for i in range(a, b)}
        return len(positions & covered) / len(positions) if positions else 1.0
