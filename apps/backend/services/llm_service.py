"""Typed Groq-first tasks with explicit failover and transport-level accounting."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import replace
import json
import logging
import math
import os
import threading
import time
import unicodedata
from typing import Any, Callable, TypeVar, cast

import httpx
from groq import AsyncGroq, APIConnectionError as GroqConnectionError
from openai import AsyncOpenAI, APIConnectionError as OpenAIConnectionError
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, NativeOutput, PromptedOutput, RunContext
from pydantic_ai.capabilities import AbstractCapability, ProcessHistory
from pydantic_ai.messages import ModelResponse, ModelResponsePart, ModelMessage, ModelRequest, RetryPromptPart, TextPart, ToolCallPart, ThinkingPart
from pydantic_ai.usage import RunUsage
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.models import Model, ModelRequestContext
from pydantic_ai.models.groq import GroqModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIJsonSchemaTransformer, OpenAIModelProfile
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.groq import GroqProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider

from services.translation_batches import BatchAnnotations, BatchResult, BatchSentence, batch_payload, decode_batch
from services.openrouter_policy import FREE_ROUTING, reasoning_settings, uses_native_output, uses_prompted_output, validate_free_model

from core.settings import Settings
from schemas.optional_hints import LinkedGroupHint, PlainTranslation, GroupHints, LinkedGroupHints, validate_translation_text
from services.azure_translation_service import AzureTranslationService
from services.jev_hints import JevHintReviewer
from services.hint_validation import bind_group_hints
from schemas.texts import FilteredWordsResponse, GeneratedMetadata, PracticeSentencesResponse, SentenceTranslation
from core.work_context import defer_capacity
from core.llm_context import llm_run_id, llm_capacity_wait, llm_check_active
from uuid import uuid4
from repositories.llm_log_repository import LlmLogRepository
from services.provider_governor import ProviderBudgetExceeded, ProviderGovernor, QuotaUnavailable
from services.hint_validation import bind_source_aligned_translation, bind_simple_translation, normalize_hints, source_tokens, bind_indexed_translation
from services.provider_errors import is_structured_output_failure
from schemas.quality import SourceAlignedTranslation, source_aligned_schema, LearningQualityError, LearningQualityReview, PracticeDrafts, PracticeQualityReview, TranslationQualityReview, SourceEvidence, SimpleIndexedTranslation, QUALITY_POLICY_VERSION, GENERATION_POLICY_VERSION, source_bound_translation_schema, single_item_review_schema, IndexedSentenceTranslation, IndexedSourceEvidence, source_bound_evidence_schema, decode_source_evidence, IndexedTranslationReview, source_bound_review_schema, decode_translation_review

logger = logging.getLogger("typeandlearn.llm")
_owner: ContextVar[str] = ContextVar("provider_owner", default="owner_local_default")
_task: ContextVar[str] = ContextVar("provider_task", default="unknown")
T = TypeVar("T", bound=BaseModel)


def should_fallback(error: Exception) -> bool:
    seen: set[int] = set()
    cause: BaseException | None = error
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if defer_capacity.get() and isinstance(cause, QuotaUnavailable):
            return False
        if isinstance(cause, UnexpectedModelBehavior):
            return True  # Bounded output repair has already been exhausted.
        if isinstance(cause, ModelHTTPError):
            body = cause.body
            data = body.get("error", body) if isinstance(body, dict) else {}
            if isinstance(data, dict) and data.get("type") == "typeandlearn_policy" and data.get("code") in {"provider_unavailable", "provider_request_capacity"}:
                return True
            if defer_capacity.get() and cause.status_code in (408, 429):
                return False
            return cause.status_code in (408, 429, 500, 502, 503, 504)
        if isinstance(cause, (httpx.TransportError, GroqConnectionError, OpenAIConnectionError)):
            return not defer_capacity.get()
        cause = cause.__cause__
    return False


class _GovernedTransport(httpx.AsyncBaseTransport):
    def __init__(self, transport: httpx.AsyncBaseTransport, governor: ProviderGovernor | None, settings: Settings):
        self.transport, self.governor, self.settings = transport, governor, settings
        self.audit = LlmLogRepository(governor.engine) if governor else None

    async def aclose(self) -> None:
        await self.transport.aclose()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.audit is None:
            return await self._send_request(request, "")
        body = (await request.aread()).decode("utf-8")
        data = json.loads(body)
        provider = {"api.groq.com": "groq", "api.deepseek.com": "deepseek", "openrouter.ai": "openrouter"}[request.url.host]
        log_id = await asyncio.to_thread(self.audit.start, _owner.get(), _task.get(), provider, str(data["model"]), body)
        started = time.monotonic()
        response = None
        error_type = None
        try:
            response = await self._send_request(request, log_id)
            await response.aread()
            return response
        except BaseException as error:
            error_type = type(error).__name__
            raise
        finally:
            await asyncio.shield(asyncio.to_thread(self.audit.finish, log_id,
                response.status_code if response is not None else None,
                response.text if response is not None else None,
                round((time.monotonic() - started) * 1000), error_type))

    async def _send_request(self, request: httpx.Request, log_id: str) -> httpx.Response:
        body_bytes = await request.aread()
        body = json.loads(body_bytes)
        hosts = {"api.groq.com": "groq", "api.deepseek.com": "deepseek", "openrouter.ai": "openrouter"}
        provider = hosts[request.url.host]
        model = str(body["model"])
        if len(body_bytes) > self.settings.llm_max_request_bytes:
            return httpx.Response(400, request=request, json={"error": {"type": "typeandlearn_policy", "code": "input_size_limit", "message": "LLM request exceeds the configured input size limit"}})
        if provider == "openrouter":
            # Public catalog preflight contains no key or learning content. Fail closed.
            catalog_request = httpx.Request("GET", "https://openrouter.ai/api/v1/models")
            catalog_response = await self.transport.handle_async_request(catalog_request)
            try:
                await catalog_response.aread()
                if catalog_response.status_code != 200:
                    raise ValueError(f"catalog HTTP {catalog_response.status_code}")
                validate_free_model(model, catalog_response.json(), native=body.get("response_format", {}).get("type") == "json_schema",
                                    prompted=body.get("response_format", {}).get("type") == "json_object")
            except (ValueError, httpx.HTTPError) as error:
                return httpx.Response(400, request=request, json={"error": {"type": "typeandlearn_policy", "code": "provider_unavailable",
                    "message": f"OpenRouter free preflight failed: {error}"}})
            finally:
                await catalog_response.aclose()
            if body.get("provider") != FREE_ROUTING or body.get("reasoning") != reasoning_settings(model) or any(key in body for key in ("models", "plugins", "route")):
                return httpx.Response(400, request=request, json={"error": {"message": "OpenRouter requires free-only routing"}})
        max_output = int(body.get("max_completion_tokens") or body.get("max_tokens") or self.settings.llm_max_output_tokens)
        input_bound = len(body_bytes) + 512 + 64 * len(body.get("messages", []))
        estimate = math.ceil(len(body_bytes) / 3) + 128
        call_id = None
        if self.governor:
            wait_limit = (self.settings.groq_max_wait_seconds if provider == "groq"
                          else self.settings.openrouter_max_wait_seconds if provider == "openrouter" else 0)
            deadline: float | None = None
            waiting = False
            callback = llm_capacity_wait.get()
            check_active = llm_check_active.get()
            try:
                while True:
                    if check_active:
                        await asyncio.to_thread(check_active)
                    try:
                        call_id = await asyncio.to_thread(self.governor.reserve, provider, model, _owner.get(), _task.get(), input_bound, estimate, max_output)
                        if self.audit and log_id:
                            await asyncio.to_thread(self.audit.attach_call, log_id, call_id)
                        break
                    except QuotaUnavailable as error:
                        if defer_capacity.get():
                            raise
                        # Local OpenRouter minute windows are normal queue admission:
                        # keep waiting without retries, fallback or failed log entries.
                        # Daily allowances and upstream cooldowns retain bounded policy.
                        queued = provider == "openrouter" and error.scope == "minute"
                        if not queued and deadline is None:
                            deadline = time.monotonic() + wait_limit
                        remaining = math.inf if queued else cast(float, deadline) - time.monotonic()
                        if remaining <= 0 or error.wait_seconds > remaining:
                            return httpx.Response(429, request=request, headers={"retry-after": str(math.ceil(error.wait_seconds))},
                                                  json={"error": {"type": "typeandlearn_policy", "code": "provider_quota", "retry_after_seconds": math.ceil(error.wait_seconds), "message": "Provider quota is unavailable; try fallback or retry later"}})
                        if not waiting and callback:
                            await asyncio.to_thread(callback, True)
                            waiting = True
                        # Recheck reconciled in-flight usage without holding a database lock.
                        await asyncio.sleep(min(error.wait_seconds, remaining, 1))
                    except ProviderBudgetExceeded as error:
                        status = 400 if error.details.get("code") == "provider_request_capacity" else 402
                        return httpx.Response(status, request=request, json={"error": {"type": "typeandlearn_policy", **error.details, "message": "AI allowance cannot fit this request"}})
            finally:
                if waiting and callback:
                    await asyncio.to_thread(callback, False)
        try:
            response = await self.transport.handle_async_request(request)
            await response.aread()
        except BaseException:
            if call_id and self.governor:
                await asyncio.shield(asyncio.to_thread(self.governor.finish, call_id, None))
            raise
        if call_id and self.governor:
            try:
                data = response.json()
            except (ValueError, UnicodeDecodeError):
                data = {}
            await asyncio.to_thread(self.governor.finish, call_id, response.status_code,
                                    data if isinstance(data, dict) else {}, dict(response.headers))
        return response


def _create_model(model_spec: str, client: httpx.AsyncClient, max_tokens: int = 2048) -> Model:
    provider_name, _, model_name = model_spec.partition(":")
    if provider_name == "deepseek":
        sdk = AsyncOpenAI(api_key=os.getenv("DEEPSEEK_API_KEY"), base_url="https://api.deepseek.com", http_client=client, max_retries=0)
        provider = DeepSeekProvider(openai_client=sdk)
        profile = (DeepSeekProvider.model_profile(model_name) or OpenAIModelProfile()).update(OpenAIModelProfile(openai_supports_tool_choice_required=False))
        return OpenAIChatModel(model_name, provider=provider, profile=profile,
                               settings={"max_tokens": max_tokens, "extra_body": {"thinking": {"type": "disabled"}}})
    if provider_name == "openrouter":
        sdk = AsyncOpenAI(api_key=os.getenv("OPENROUTER_API_KEY"), base_url="https://openrouter.ai/api/v1", http_client=client, max_retries=0)
        profile = OpenAIModelProfile(supports_json_schema_output=uses_native_output(model_name), supports_json_object_output=uses_prompted_output(model_name),
                                     json_schema_transformer=OpenAIJsonSchemaTransformer)
        return OpenAIChatModel(model_name, provider=OpenRouterProvider(openai_client=sdk), profile=profile,
                               settings={"max_tokens": max_tokens, "extra_body": {"provider": FREE_ROUTING, "reasoning": reasoning_settings(model_name)}})
    if provider_name == "groq":
        sdk = AsyncGroq(api_key=os.getenv("GROQ_API_KEY"), http_client=client, max_retries=0)
        # The pinned SDK predates Groq native schemas for Qwen 3.8.
        profile = OpenAIModelProfile(supports_json_schema_output=True, json_schema_transformer=OpenAIJsonSchemaTransformer) if model_name == "qwen/qwen3.8-27b" else None
        return GroqModel(model_name, provider=GroqProvider(groq_client=sdk), profile=profile, settings={
            "max_tokens": max_tokens,
            "extra_body": {"reasoning_effort": "none" if model_name.startswith("qwen/") else "low"},
        })
    raise ValueError(f"Unsupported LLM provider: {provider_name}")


def _can_create_model(model_spec: str) -> bool:
    provider, _, model = model_spec.partition(":")
    if not model or provider not in ("groq", "deepseek", "openrouter"):
        raise ValueError("LLM models must use a groq:, deepseek:, or openrouter: prefix")
    if provider == "openrouter" and (not model.endswith(":free") or "/" not in model):
        raise ValueError("OpenRouter requires an explicit :free model ID")
    return bool(os.getenv({"groq": "GROQ_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "openrouter": "OPENROUTER_API_KEY"}[provider]))


def _compact_repair_history(messages: list[ModelMessage]) -> list[ModelMessage]:
    """Regenerate from original inputs and feedback without replaying invalid output."""
    if not any(isinstance(message, ModelRequest) and any(isinstance(part, RetryPromptPart) for part in message.parts) for message in messages):
        return messages
    compact = []
    for message in messages:
        if isinstance(message, ModelResponse):
            parts: list[ModelResponsePart] = []
            for part in message.parts:
                if isinstance(part, TextPart):
                    parts.append(replace(part, content="Invalid structured response omitted. Regenerate the complete response from the original input and validation feedback."))
                elif isinstance(part, ToolCallPart):
                    parts.append(replace(part, args={}))
                elif not isinstance(part, ThinkingPart):
                    parts.append(part)
            compact.append(replace(message, parts=parts))
        elif isinstance(message, ModelRequest):
            request_parts = []
            for part in message.parts:
                if isinstance(part, RetryPromptPart) and isinstance(part.content, list):
                    feedback = "\n".join(f"{'.'.join(str(key) for key in error['loc'])}: {error['msg']}" for error in part.content)
                    request_parts.append(replace(part, content=feedback))
                else:
                    request_parts.append(part)
            compact.append(replace(message, parts=request_parts))
        else:
            compact.append(message)
    return compact


class _StructuredOutputRepair(AbstractCapability[None]):
    async def on_model_request_error(self, ctx: RunContext[None], *,
                                     request_context: ModelRequestContext, error: Exception) -> ModelResponse:
        if isinstance(error, ModelHTTPError) and is_structured_output_failure(error.status_code, error.body):
            # Share the SDK's existing output-repair counter; never add a nested
            # retry loop or echo the provider's failed_generation content.
            raise ModelRetry("The provider generated output outside the response schema. Return complete valid JSON with every array and object closed, using only the declared fields, types and allowed enum values.") from error
        raise error


class LlmNotConfiguredError(RuntimeError):
    pass


class LlmService:
    def __init__(self, translation_prompt_path: str, practice_prompt_path: str,
                 model_name: str, structured_model_name: str,
                 fallback_models: list[str] | None = None, *, governor: ProviderGovernor | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._model_name, self._structured_model_name = model_name, structured_model_name
        self._fallbacks = fallback_models or []
        self._governor = governor
        self.hint_reviewer: JevHintReviewer | None = None
        self.translation_engine: AzureTranslationService | None = None
        self._settings = governor.settings if governor else Settings()
        self._prompts = {
            "translation": self._read_prompt(translation_prompt_path),
            "translation_plain": self._read_prompt("apps/backend/prompts/translate_only.md"),
            "hint_groups": self._read_prompt("apps/backend/prompts/group_hints.md"),
            "translation_batch": self._read_prompt("apps/backend/prompts/annotate_batch.md") + "\n\n" + self._read_prompt(translation_prompt_path),
            "practice": self._read_prompt(practice_prompt_path),
            "metadata": self._read_prompt("apps/backend/prompts/metadata_prompt.txt"),
            "translation_source": self._read_prompt("apps/backend/prompts/analyze_source.md"),
            "filter": self._read_prompt("apps/backend/prompts/filter_words_prompt.txt"),
            **{f"{task}_review": (self._read_prompt("apps/backend/prompts/review_learning.md") + "\n" +
                                   self._read_prompt(f"apps/backend/prompts/review_{task}.md"))
               for task in ("translation", "practice", "metadata")},
        }
        specs = list(dict.fromkeys([model_name, structured_model_name, *self._fallbacks]))
        available = [spec for spec in specs if _can_create_model(spec)]
        self.is_configured = bool(available)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._loop_lock = threading.Lock()
        self._client: httpx.AsyncClient | None = None
        self._models: dict[str, Model] = {}
        if available:
            self._client = httpx.AsyncClient(timeout=30, transport=_GovernedTransport(transport or httpx.AsyncHTTPTransport(retries=0), governor, self._settings))
            self._models = {spec: _create_model(spec, self._client, self._settings.llm_max_output_tokens) for spec in available}

    @staticmethod
    def _read_prompt(path: str) -> str:
        with open(path, encoding="utf-8") as file:
            return file.read()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def structured_model_name(self) -> str:
        return self._structured_model_name

    @property
    def usage_recorded_at_transport(self) -> bool:
        return self._governor is not None

    def _submit(self, coroutine):
        # Sync API threads and async workers share one provider loop and HTTP pool.
        with self._loop_lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="typeandlearn-providers")
                self._thread.start()
            return asyncio.run_coroutine_threadsafe(coroutine, self._loop)

    async def aclose(self) -> None:
        if self._client is not None:
            await asyncio.wrap_future(self._submit(self._client.aclose()))
        if self._loop is not None and self._thread is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
            await asyncio.to_thread(self._thread.join)
            self._loop.close()
            self._loop, self._thread = None, None

    async def _execute(self, task: str, prompt: str, output_type: type[T], owner_id: str, source_text: str | None = None, review_items: int | None = None, review_hint_groups: list[int] | None = None, review_hint_count: int = 0, review_relation_hints: list[list[int]] | None = None, fixed_groups: list[LinkedGroupHint] | None = None) -> tuple[T, Any, str]:
        if not self.is_configured:
            raise LlmNotConfiguredError("LLM provider credentials are not configured.")
        owner_token, task_token = _owner.set(owner_id), _task.set(task)
        run_token = llm_run_id.set(llm_run_id.get() or uuid4().hex)
        primary = self._model_name if task in {"translation", "translation_plain", "hint_groups", "translation_batch"} else self._structured_model_name
        specs = [spec for spec in dict.fromkeys([primary, *self._fallbacks]) if spec in self._models]
        try:
            for index, spec in enumerate(specs):
                response_type = cast(type[T], source_bound_translation_schema(source_tokens(source_text or ""))) if output_type is SentenceTranslation else output_type
                if output_type is SourceEvidence:
                    response_type = cast(type[T], source_bound_evidence_schema(review_items or 0))
                if issubclass(output_type, TranslationQualityReview):
                    response_type = cast(type[T], single_item_review_schema(source_bound_review_schema(review_hint_count, review_hint_groups or [], len(review_relation_hints or []))))
                output = NativeOutput(response_type, strict=True) if spec.startswith(("groq:", "openrouter:")) and self._models[spec].profile.supports_json_schema_output else response_type
                if spec.startswith("openrouter:") and uses_prompted_output(spec.split(":", 1)[1]):
                    output = PromptedOutput(response_type)
                agent = cast(Agent[None, T], Agent(
                    self._models[spec],
                    output_type=output,
                    system_prompt=self._prompts[task],
                    retries=1,
                    capabilities=[_StructuredOutputRepair(), ProcessHistory(_compact_repair_history)],
                ))
                @agent.output_validator
                def validate_result(result: T) -> T:
                    wire_result = result
                    if isinstance(result, IndexedSourceEvidence):
                        result = cast(T, decode_source_evidence(result))
                    if isinstance(result, IndexedTranslationReview):
                        result = cast(T, decode_translation_review(result, review_relation_hints or []))
                    try:
                        if isinstance(result, PlainTranslation):
                            validate_translation_text(source_text or "", result.translation)
                        elif isinstance(result, LinkedGroupHints) and fixed_groups is not None:
                            merged = LinkedGroupHints(translation_hints=[*fixed_groups, *result.translation_hints])
                            bind_group_hints(source_text or "", merged)
                        elif isinstance(result, (GroupHints, LinkedGroupHints)):
                            bind_group_hints(source_text or "", result)
                        elif isinstance(result, SourceAlignedTranslation):
                            bind_source_aligned_translation(source_text or "", result)
                        elif isinstance(result, SimpleIndexedTranslation):
                            bind_simple_translation(source_text or "", result)
                        elif isinstance(result, IndexedSentenceTranslation):
                            bind_indexed_translation(source_text or "", result)
                        elif isinstance(result, LearningQualityReview):
                            if result.approved == bool(result.issues):
                                raise ValueError("Approval must agree with the absence of material issues")
                            if any(issue.item_index >= (review_items or 1) for issue in result.issues):
                                raise ValueError("A review issue references an item outside this candidate")
                            if isinstance(result, TranslationQualityReview):
                                if not result.source_meaning.strip() or any(not c.explanation.strip() for c in result.chunk_checks):
                                    raise ValueError("Semantic audits require nonempty meanings and explanations")
                                indices = [check.hint_index for check in result.chunk_checks]
                                if (len(set(indices)) != len(indices)
                                        or not set(review_hint_groups or []) <= set(indices)
                                        or any(index >= review_hint_count for index in indices)):
                                    raise ValueError("Audit every multiword hint once; additional singleton audits must use unique valid hint indices")
                                if any(getattr(issue, "hint_index", None) is not None and getattr(issue, "hint_index") >= review_hint_count for issue in result.issues):
                                    raise ValueError("Hint issue indices must address the current hint list")
                                meaning_indices = [check.hint_index for check in result.hint_checks]
                                if sorted(meaning_indices) != list(range(review_hint_count)):
                                    raise ValueError("Assess the language and contextual meaning of every hint exactly once")
                                if any(not check.english_meaning.strip() for check in result.hint_checks):
                                    raise ValueError("Each hint assessment needs its independent English meaning")
                                relation_indices = [check.relation_index for check in result.relation_checks]
                                expected_relations = review_relation_hints or []
                                if sorted(relation_indices) != list(range(len(expected_relations))):
                                    raise ValueError("Assess every source relation exactly once")
                                for check in result.relation_checks:
                                    if sorted(check.hint_indices) != sorted(expected_relations[check.relation_index]):
                                        raise ValueError("Relation checks must address all and only the linked candidate hints")
                                dimensions = {issue.dimension for issue in result.issues}
                                if any(check.language == "not_english" or not check.meaning_supported for check in result.hint_checks) and "hints" not in dimensions:
                                    raise ValueError("Every untranslated or unsupported hint needs a material hint issue")
                                if any(not check.meaning_supported for check in result.relation_checks) and "hints" not in dimensions:
                                    raise ValueError("Unsupported meaning across linked hints requires a material hint issue")
                                if not result.translation_supported and "meaning" not in dimensions:
                                    raise ValueError("Unsupported translation meaning requires a material meaning issue")
                                if (not result.english_hints_supported or any(c.judgment == "overgrouped" for c in result.chunk_checks)) and "hints" not in dimensions:
                                    raise ValueError("Unsupported or overgrouped hints require a material hint issue")
                            if isinstance(result, PracticeQualityReview):
                                if any(not check.literal_meaning.strip() for check in result.item_assessments):
                                    raise ValueError("Every exercise needs a nonempty literal meaning")
                                indices = [check.item_index for check in result.item_assessments]
                                if sorted(indices) != list(range(review_items or 5)):
                                    raise ValueError("Assess every exercise exactly once")
                                flagged = {check.item_index for check in result.item_assessments
                                           if not (check.plausible and check.level_fit and check.meaningful_variation)}
                                if not flagged <= {issue.item_index for issue in result.issues}:
                                    raise ValueError("Every failed exercise assessment requires a material issue")
                        elif isinstance(result, SourceEvidence):
                            if sorted(w.word_index for w in result.words) != list(range(review_items or 0)):
                                raise ValueError("Analyze every source word occurrence exactly once, using zero-based indices")
                            if not result.source_meaning.strip() or any(not all((w.lemma.strip(), w.role.strip(), w.meaning.strip())) for w in result.words):
                                raise ValueError("Source evidence must explain each word's lemma, role and contextual contribution")
                            for relation in result.relations:
                                if len(set(relation.word_indices)) != len(relation.word_indices) or any(i < 0 or i >= (review_items or 0) for i in relation.word_indices) or not relation.meaning.strip():
                                    raise ValueError("Relations must address unique actual source-word indices and explain their meaning")
                        elif isinstance(result, SentenceTranslation):
                            if not result.translation.strip():
                                raise ValueError("The English translation must not be empty")
                            result.translation_hints = normalize_hints(source_text or "", result.translation_hints)
                        elif isinstance(result, PracticeDrafts):
                            normalized = [" ".join(unicodedata.normalize("NFC", s.sentence).casefold().split()) for s in result.sentences]
                            errors = []
                            if source_text:
                                source_key = "\0" + "\0".join(w.casefold() for w in source_tokens(source_text)) + "\0"
                                for index, sentence in enumerate(result.sentences, start=1):
                                    sentence_key = "\0" + "\0".join(w.casefold() for w in source_tokens(sentence.sentence)) + "\0"
                                    if sentence_key != "\0\0" and sentence_key in source_key:
                                        errors.append(f"Exercise {index}: Generate new practice rather than copying a source sentence")
                            if len(set(normalized)) != 5:
                                errors.append("Generate five distinct exercises, not duplicate sentences")
                            for index, sentence in enumerate(result.sentences, start=1):
                                if not sentence.sentence.strip():
                                    errors.append(f"Exercise {index}: The source sentence must not be empty")
                            if errors:
                                raise ValueError("\n".join(errors))
                    except ValueError as error:
                        raise ModelRetry(str(error)) from error
                    return wire_result
                try:
                    output_tokens = self._settings.llm_max_output_tokens
                    annotation_items = 0
                    if task in {"translation", "hint_groups"}:
                        annotation_items = len(source_tokens(source_text or ""))
                    elif task == "translation_batch":
                        annotation_items = review_items or 0
                    elif task == "translation_source":
                        annotation_items = review_items or 0
                    elif task == "translation_review":
                        annotation_items = review_hint_count
                    if annotation_items:
                        output_tokens = min(self._settings.llm_annotation_max_output_tokens,
                                            max(output_tokens, 512 + 64 * annotation_items))
                    elif task == "practice":
                        output_tokens = min(self._settings.llm_practice_max_output_tokens, output_tokens)
                    result = await agent.run(prompt, model_settings={"max_tokens": output_tokens})
                    decoded = bind_source_aligned_translation(source_text or "", result.output) if isinstance(result.output, SourceAlignedTranslation) else bind_simple_translation(source_text or "", result.output) if isinstance(result.output, SimpleIndexedTranslation) else bind_indexed_translation(source_text or "", result.output) if isinstance(result.output, IndexedSentenceTranslation) else result.output
                    if isinstance(result.output, IndexedSourceEvidence):
                        decoded = decode_source_evidence(result.output)
                    if isinstance(result.output, IndexedTranslationReview):
                        decoded = decode_translation_review(result.output, review_relation_hints or [])
                    return cast(T, decoded), result.usage(), spec
                except Exception as error:
                    if index == len(specs) - 1 or not should_fallback(error):
                        raise
                    logger.warning("Switching provider after transient failure", extra={"model": spec, "status_code": getattr(error, "status_code", None)})
            raise LlmNotConfiguredError("No model is configured for this task.")
        finally:
            llm_run_id.reset(run_token)
            _owner.reset(owner_token)
            _task.reset(task_token)

    @staticmethod
    def _source_sample(text: str, limit: int = 6000) -> dict:
        if len(text) <= limit:
            return {"sampled": False, "total_characters": len(text), "text": text}
        width = limit // 3
        middle = len(text) // 2
        return {"sampled": True, "total_characters": len(text),
                "excerpts": [text[:width], text[middle - width // 2:middle + width // 2], text[-width:]]}

    @staticmethod
    def _review_candidate(output: BaseModel) -> dict:
        """Blind the critic to generator rationales and transport/accounting fields."""
        if isinstance(output, GeneratedMetadata):
            return output.model_dump(include={"language", "title", "author", "category", "difficulty_level", "header_lines"})
        if isinstance(output, SentenceTranslation):
            return {"translation": output.translation,
                    "hints": [{"hint_index": index, "words": h.words, "hint": h.hint,
                               **({"word_indices": h._source_indices} if h._source_indices is not None else {})}
                              for index, h in enumerate(output.translation_hints)]}
        assert isinstance(output, PracticeDrafts)
        return {"sentences": [{"source": s.sentence} for s in output.sentences]}

    async def _source_evidence(self, prompt: str, owner_id: str) -> tuple[SourceEvidence, Any, str]:
        # This separate request has no candidate, generator rationale or prior verdict.
        # The token list is generated by our own translation-prompt serializer.
        tokens = json.loads(prompt)["source_tokens"]
        return await self._execute("translation_source", prompt, SourceEvidence, owner_id,
                                   review_items=len(tokens))

    async def _review_output(self, task: str, prompt: str, output: BaseModel,
                             owner_id: str, source_evidence: SourceEvidence | None = None) -> tuple[LearningQualityReview, Any, str]:
        review_type: type[LearningQualityReview] = LearningQualityReview
        hint_indices = []
        if isinstance(output, SentenceTranslation):
            review_type = TranslationQualityReview
            hint_indices = [index for index, hint in enumerate(output.translation_hints) if len(hint.words) > 1]
        elif isinstance(output, PracticeDrafts):
            review_type = PracticeQualityReview
        if not isinstance(output, PracticeDrafts):
            review_type = single_item_review_schema(review_type)
        usage = RunUsage()
        relation_hints = []
        payload = {"task": task, "task_input": json.loads(prompt), "candidate": self._review_candidate(output)}
        if isinstance(output, SentenceTranslation):
            evidence = source_evidence
            if evidence is None:
                evidence, evidence_usage, _ = await self._source_evidence(prompt, owner_id)
                usage.incr(evidence_usage)
            payload["source_evidence"] = evidence.model_dump()
            # Local positions link relation audits to actual candidate groups.
            slots = json.loads(prompt)["source_tokens"]
            available = list(range(len(slots)))
            for hint, candidate_hint in zip(output.translation_hints, payload["candidate"]["hints"]):
                indices = hint._source_indices
                if indices is None:
                    indices = []
                    for word in hint.words:
                        match = next((i for i in available if slots[str(i)] == word), None)
                        if match is not None:
                            indices.append(match)
                            available.remove(match)
                candidate_hint["word_indices"] = indices
            for index, relation in enumerate(evidence.relations):
                linked = [h["hint_index"] for h in payload["candidate"]["hints"]
                          if set(h["word_indices"]) & set(relation.word_indices)]
                relation_hints.append(linked)
                payload["source_evidence"]["relations"][index]["relation_index"] = index
            payload["multiword_hint_indices"] = hint_indices
        review_prompt = self._input_json(payload)
        review, review_usage, spec = await self._execute(f"{task}_review", review_prompt, review_type, owner_id,
            review_items=len(output.sentences) if isinstance(output, PracticeDrafts) else 1,
            review_hint_groups=hint_indices,
            review_hint_count=len(output.translation_hints) if isinstance(output, SentenceTranslation) else 0,
            review_relation_hints=relation_hints)
        usage.incr(review_usage)
        return review, usage, spec

    async def _generate_once(self, task: str, prompt: str, output_type: type[T],
                             owner_id: str, source_text: str | None = None) -> tuple[T, Any, str]:
        """Generate with structural validation and the existing bounded format repair."""
        token = llm_run_id.set(llm_run_id.get() or uuid4().hex)
        try:
            wire_type = source_aligned_schema(source_tokens(source_text or "")) if output_type is SentenceTranslation else output_type
            output, usage, spec = await self._execute(task, prompt, cast(type[T], wire_type), owner_id, source_text)
            if isinstance(output, (SentenceTranslation, PracticeSentencesResponse)):
                setattr(output, "quality_policy", GENERATION_POLICY_VERSION)
            return output, usage, spec
        finally:
            llm_run_id.reset(token)

    async def _execute_checked(self, task: str, prompt: str, output_type: type[T],
                               owner_id: str, source_text: str | None = None) -> tuple[T, RunUsage, str]:
        """Generate, critique in fresh context, revise once, then fail closed if needed."""
        task_input = json.loads(prompt)
        token = llm_run_id.set(llm_run_id.get() or uuid4().hex)
        total = RunUsage()
        source_evidence = None
        try:
            for attempt in range(2):
                output, usage, spec = await self._execute(task, self._input_json(task_input), output_type, owner_id, source_text)
                total.incr(usage)
                if task == "translation" and source_evidence is None:
                    source_evidence, evidence_usage, _ = await self._source_evidence(prompt, owner_id)
                    total.incr(evidence_usage)
                review, review_usage, _ = await self._review_output(task, prompt, output, owner_id, source_evidence)
                total.incr(review_usage)
                if review.approved:
                    if isinstance(output, (SentenceTranslation, PracticeSentencesResponse)):
                        setattr(output, "quality_policy", QUALITY_POLICY_VERSION)
                    return output, total, spec
                if attempt == 0:
                    task_input["revision"] = {
                        "previous_candidate": self._review_candidate(output),
                        "material_issues": [i.model_dump() for i in review.issues],
                    }
            raise LearningQualityError("Learning content did not pass bounded semantic review")
        finally:
            llm_run_id.reset(token)

    @staticmethod
    def _input_json(data: dict) -> str:
        """Serialize task data once; nested inputs stay objects, never prompt strings."""
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _translation_prompt(title: str, context: str, target_sentence: str, source_language: str) -> str:
        return LlmService._input_json({"language": source_language, "title": title,
            "context": context, "sentence": target_sentence, "source_tokens": {str(i): word for i, word in enumerate(source_tokens(target_sentence))}})

    @property
    def supports_sentence_batches(self) -> bool:
        # Paragraph batching is parked after unusable live provider output.
        # Normal enrichment uses the validated one-sentence request path.
        return False

    def plan_translation_batches(self, items: list[BatchSentence], title: str, context: str,
                                 paragraphs: dict[int, str], language: str) -> list[list[BatchSentence]]:
        from services.translation_batches import plan_batches
        return plan_batches(items, title, context, paragraphs, language,
                            max_input_tokens=self._settings.translation_batch_input_tokens,
                            max_request_bytes=self._settings.llm_max_request_bytes,
                            max_output_tokens=self._settings.llm_annotation_max_output_tokens)

    async def _translate_batch(self, title: str, context: str, items: list[BatchSentence],
                               paragraphs: dict[int, str], owner_id: str, source_language: str) -> BatchResult:
        prompt = self._input_json(batch_payload(items, title, context, paragraphs, source_language))
        output, usage, spec = await self._execute("translation_batch", prompt, BatchAnnotations, owner_id,
            review_items=sum(len(source_tokens(s.text)) for s in items) + 2 * len(items))
        result = decode_batch(output, items)
        result.usage, result.provider, result.model = usage, *spec.split(":", 1)
        for translated in result.translations.values():
            setattr(translated, "provider", result.provider)
            setattr(translated, "model", result.model)
        return result

    async def translate_batch_async(self, title: str, context: str, items: list[BatchSentence],
                                    paragraphs: dict[int, str], owner_id: str = "owner_local_default",
                                    source_language: str = "German") -> BatchResult:
        return await asyncio.wrap_future(self._submit(self._translate_batch(
            title, context, items, paragraphs, owner_id, source_language)))

    async def translate_sentence_with_usage_async(self, title: str, context: str, target_sentence: str,
                                                  owner_id: str = "owner_local_default", source_language: str = "German") -> tuple[SentenceTranslation, Any]:
        result, usage, spec = await asyncio.wrap_future(self._submit(self._generate_once("translation",
            self._translation_prompt(title, context, target_sentence, source_language), SentenceTranslation, owner_id, target_sentence)))
        setattr(result, "provider", spec.split(":", 1)[0])
        setattr(result, "model", spec.split(":", 1)[1])
        return result, usage

    async def translate_sentence_async(self, title: str, context: str, target_sentence: str,
                                       owner_id: str = "owner_local_default", source_language: str = "German") -> SentenceTranslation:
        output, usage = await self.translate_sentence_with_usage_async(title, context, target_sentence, owner_id, source_language)
        setattr(output, "usage", usage)
        return output

    def translate_sentence(self, title: str, context: str, target_sentence: str,
                           owner_id: str = "owner_local_default", source_language: str = "German") -> SentenceTranslation:
        return asyncio.run(self.translate_sentence_async(title, context, target_sentence, owner_id, source_language))

    async def translate_text_async(self, title: str, context: str, target_sentence: str,
                                   owner_id: str = "owner_local_default", source_language: str = "German") -> SentenceTranslation:
        """Saveable translation with no dependency on optional hint generation."""
        prompt = self._input_json({"language": source_language, "title": title,
                                  "context": context, "sentence": target_sentence})
        output, usage, spec = await asyncio.wrap_future(self._submit(self._generate_once(
            "translation_plain", prompt, PlainTranslation, owner_id, target_sentence)))
        result = SentenceTranslation(translation=output.translation.strip(), translation_hints=[])
        setattr(result, "usage", usage)
        setattr(result, "quality_policy", GENERATION_POLICY_VERSION)
        setattr(result, "provider", spec.split(":", 1)[0])
        setattr(result, "model", spec.split(":", 1)[1])
        return result

    async def generate_hints_async(self, source: str, translation: str, language: str,
                                   owner_id: str) -> list:
        from services.grammar_evidence import grammar_evidence
        evidence = await asyncio.to_thread(grammar_evidence, source, language)
        prompt = self._input_json({"language": language, "sentence": source, "translation": translation,
                                  "source_tokens": {str(i): word for i, word in enumerate(source_tokens(source))},
                                  "grammar_evidence": evidence})
        output, _, _ = await asyncio.wrap_future(self._submit(self._generate_once(
            "hint_groups", prompt, LinkedGroupHints, owner_id, source)))
        hints = bind_group_hints(source, output)
        reviewer = self.hint_reviewer
        if reviewer is None:
            return hints

        async def regenerate(fixed: list[LinkedGroupHint], rejected: list[LinkedGroupHint],
                             feedback: dict[int, str]) -> LinkedGroupHints:
            task = json.loads(prompt)
            task["revision"] = {"instruction": "Return ONLY replacements for these groups, covering exactly their occurrence IDs once. You may split or regroup them. Use the full source sentence as context.",
                "groups": [{"previous": g.model_dump(), "feedback": feedback[g.word_indices[0]]} for g in rejected]}
            revised, _, _ = await asyncio.wrap_future(self._submit(self._execute(
                "hint_groups", self._input_json(task), LinkedGroupHints, owner_id, source, fixed_groups=fixed)))
            return revised

        return await reviewer.review_and_repair(source, translation, language, owner_id, hints, output, regenerate)

    @staticmethod
    def _practice_source(context: dict | None) -> str:
        sample = (context or {}).get("source", {})
        return sample.get("text", "") or " ".join(sample.get("excerpts", []))

    async def draft_practice_sentences_async(self, words: list[str], owner_id: str, source_language: str, learning_context: dict):
        drafts, _, _ = await asyncio.wrap_future(self._submit(self._generate_once("practice",
            self._input_json({"language": source_language, "words": words, "learning_context": learning_context}),
            PracticeDrafts, owner_id, self._practice_source(learning_context))))
        return drafts

    async def _generate_practice(self, words: list[str], owner_id: str,
                                           source_language: str, learning_context: dict | None,
                                           resume: dict | None = None, checkpoint: Callable[[dict], None] | None = None) -> tuple[PracticeSentencesResponse, RunUsage, str]:
        token = llm_run_id.set(llm_run_id.get() or uuid4().hex)
        try:
            if resume:
                drafts = PracticeDrafts.model_validate(resume["drafts"])
                sentences = list(resume.get("sentences", []))
                usage, spec = RunUsage(), resume["spec"]
            else:
                drafts, usage, spec = await self._generate_once("practice",
                    self._input_json({"language": source_language, "words": words, "learning_context": learning_context or {}}),
                    PracticeDrafts, owner_id, self._practice_source(learning_context))
                sentences = []
            async def save_checkpoint():
                if checkpoint:
                    await asyncio.to_thread(checkpoint, {"drafts": drafts.model_dump(mode="json"),
                        "sentences": sentences, "spec": spec})
            # Save stable drafts before any translation, including on an empty result.
            await save_checkpoint()
            for draft in drafts.sentences[len(sentences):]:
                hints = []
                alignment_metadata = None
                if self.translation_engine and source_language.lower() == "german":
                    translated = await self.translation_engine.translate_text_async("Practice exercise", "", draft.sentence, owner_id, source_language)
                    hints = translated.translation_hints
                    alignment_metadata = translated.alignment_metadata
                else:
                    translated, annotation_usage, _ = await self._generate_once("translation_plain",
                        self._input_json({"language": source_language, "title": "Practice exercise",
                                          "context": "", "sentence": draft.sentence}),
                        PlainTranslation, owner_id, draft.sentence)
                    usage.incr(annotation_usage)
                sentences.append({"sentence": draft.sentence, "translation": translated.translation,
                                  "translation_hints": [h.model_dump(mode="json") for h in hints],
                                  "alignment_metadata": alignment_metadata.model_dump(mode="json") if alignment_metadata else None})
                await save_checkpoint()
            output = PracticeSentencesResponse.model_validate({"sentences": sentences})
            setattr(output, "quality_policy", GENERATION_POLICY_VERSION)
            return output, usage, spec
        finally:
            llm_run_id.reset(token)

    async def generate_practice_sentences_with_usage_async(self, words: list[str], owner_id: str = "owner_local_default", source_language: str = "German", learning_context: dict | None = None, *, resume: dict | None = None, checkpoint: Callable[[dict], None] | None = None) -> tuple[PracticeSentencesResponse, Any]:
        output, usage, spec = await asyncio.wrap_future(self._submit(
            self._generate_practice(words, owner_id, source_language, learning_context, resume, checkpoint)))
        setattr(output, "provider", spec.split(":", 1)[0])
        setattr(output, "model", spec.split(":", 1)[1])
        return output, usage

    async def generate_practice_sentences_async(self, words: list[str], owner_id: str = "owner_local_default", source_language: str = "German", learning_context: dict | None = None, *, resume: dict | None = None, checkpoint: Callable[[dict], None] | None = None) -> PracticeSentencesResponse:
        output, usage = await self.generate_practice_sentences_with_usage_async(words, owner_id, source_language, learning_context, resume=resume, checkpoint=checkpoint)
        setattr(output, "usage", usage)
        return output

    def generate_practice_sentences(self, words: list[str], owner_id: str = "owner_local_default", source_language: str = "German") -> PracticeSentencesResponse:
        return asyncio.run(self.generate_practice_sentences_async(words, owner_id, source_language))

    def extract_metadata(self, text: str, owner_id: str = "owner_local_default") -> GeneratedMetadata:
        output, _, _ = self._submit(self._generate_once("metadata", self._input_json({"source": self._source_sample(text)}), GeneratedMetadata, owner_id)).result()
        return output

    def filter_meaningful_words(self, raw_frequencies: list[dict], language: str,
                                owner_id: str = "owner_local_default") -> FilteredWordsResponse:
        output, _, _ = self._submit(self._execute("filter", self._input_json({"language": language, "raw_frequencies": raw_frequencies}), FilteredWordsResponse, owner_id)).result()
        return output
