"""One independently resumable operation per leased queue item."""
import asyncio

from core.llm_context import llm_check_active, llm_text_id
from core.work_context import LeaseLostError, defer_capacity
from models.cache import compute_translation_hash
from repositories.cache_repository import DailyBudgetExceededError
from repositories.workflow_repository import WorkflowRepository, input_revision, revision
from schemas.optional_hints import validate_translation_text
from schemas.texts import HintGroup, SentenceTranslation
from services.hint_validation import normalize_hints
from services.provider_governor import ProviderBudgetExceeded
from services.translation_context import CACHE_SUFFIX, nearby_context
from services.word_selection import EXERCISE_SEED_LIMIT, select_top_words


class DurableWorkflow:
    def __init__(self, service):
        self.service = service
        self.repo = service._repository
        self.work = WorkflowRepository(self.repo._engine)

    def run(self, job, check):
        if job.text_id is None:
            raise ValueError("Work item has no text")
        parent = self.repo.load_one_text(job.text_id, job.owner_id)
        if parent is None:
            raise LeaseLostError("Text was deleted")
        if job.payload.get("revision", revision(parent)) != revision(parent):
            raise LeaseLostError("Work belongs to a superseded input revision")
        token = llm_text_id.set(job.text_id)
        active = llm_check_active.set(check)
        deferred = defer_capacity.set(True)
        try:
            check()
            if job.task_type in {"practice_hints", "background_hints"}:
                self.service.process_hints(job.text_id, job.owner_id, job.payload, check)
            elif job.task_type == "prepare_text":
                self.service._prepare_intake(parent, check, defer_optional_metadata=True)
                self.work.schedule(job.text_id, job.owner_id)
            elif job.task_type in {"translate_original", "practice_translation"}:
                rows = self.repo.load_sentences(job.text_id, job.owner_id)
                row = next((r for r in rows if r.id == job.payload["sentence_id"]), None)
                if row is None:
                    raise LeaseLostError("Sentence was deleted")
                if row.status == "processed":
                    return
                if input_revision(row.original_text, parent.language) != job.payload["input_revision"]:
                    raise LeaseLostError("Sentence input revision changed")
                context = nearby_context([r.original_text for r in rows], rows.index(row))
                result = self.translate(parent, row.original_text, context, check)
                self.work.save_original(job, row, parent.language, result)
                self.service.queue_background_hints(job.text_id, job.owner_id)
            elif job.task_type == "draft_exercises":
                frequencies = self.repo.load_word_frequencies(job.text_id, job.owner_id)
                learned = self.repo.load_learned_words(job.owner_id, parent.language)
                words = [word.word for word in select_top_words(frequencies, EXERCISE_SEED_LIMIT, learned)]
                legacy = job.payload.get("legacy_checkpoint")
                if legacy:
                    drafts = [d["sentence"] for d in legacy["drafts"]["sentences"]]
                    self.work.save_drafts(job, drafts, legacy.get("sentences", []))
                    return
                if "drafts" in job.payload:
                    self.work.save_drafts(job, job.payload["drafts"])
                    return
                if not words or getattr(self.service._llm, "is_configured", True) is False:
                    self.repo.save_optional_work(job.text_id, job.owner_id, "exercises", "skipped")
                    return
                if self.repo.load_practice_sentences(job.text_id, job.owner_id) and not (parent.intake_options or {}).get("regenerate_practice"):
                    self.repo.save_optional_work(job.text_id, job.owner_id, "exercises", "ready")
                    return
                self.budget(job.owner_id)
                context = self.service._exercise_learning_context(parent,
                    self.repo.load_sentences(job.text_id, job.owner_id), frequencies, learned, words)
                drafts = asyncio.run(self.service._llm.draft_practice_sentences_async(words, job.owner_id, parent.language, context))
                check()
                self.work.save_drafts(job, [d.sentence for d in drafts.sentences])
            elif job.task_type == "translate_exercise":
                if job.payload.get("result"):
                    return
                source = job.payload["source"]
                if input_revision(source, parent.language) != job.payload["input_revision"]:
                    raise LeaseLostError("Exercise input revision changed")
                result = self.translate(parent, source, "", check)
                self.work.save_exercise(job, {"sentence": source, **result})
            elif job.task_type == "publish_exercises":
                self.work.publish(job)
                self.service.queue_background_hints(job.text_id, job.owner_id)
            elif job.task_type == "metadata_lookup":
                if not (parent.intake_options or {}).get("metadata_done"):
                    if getattr(self.service._llm, "is_configured", True) is False:
                        raise ProviderBudgetExceeded("Provider unavailable", code="provider_unavailable")
                    result = self.service._llm.extract_metadata(parent.source_text or "", owner_id=job.owner_id)
                    check()
                    # Optional metadata never changes already prepared source/language.
                    values = result.model_dump()
                    values.pop("language", None)
                    self.repo.apply_metadata(job.text_id, job.owner_id, values, inferred=True)
            elif job.task_type == "dictionary_lookup":
                words = select_top_words(self.repo.load_word_frequencies(job.text_id, job.owner_id),
                    learned=self.repo.load_learned_words(job.owner_id, parent.language))
                self.service._fill_missing_definitions(parent, words, check)
                definitions = self.repo.load_definitions(job.owner_id, parent.language)
                if any(not (definitions.get(w.word) or w.translation or "").strip() for w in words):
                    raise RuntimeError("Some dictionary definitions remain unavailable")
                self.repo.save_optional_work(job.text_id, job.owner_id, "dictionary", "ready")
            else:
                raise ValueError("Unsupported work type")
        finally:
            defer_capacity.reset(deferred)
            llm_check_active.reset(active)
            llm_text_id.reset(token)

    def budget(self, owner):
        cache = self.service._cache_repository
        if cache and not cache.check_daily_budget(owner, self.service._daily_token_limit):
            raise DailyBudgetExceededError("Daily application token budget exhausted")

    def translate(self, parent, source, context, check):
        svc = self.service
        translator = svc._translation_engine if svc._translation_engine and parent.language.lower() == "german" else svc._llm
        version = svc._prompt_version + CACHE_SUFFIX + ":translation-only-v2"
        key = compute_translation_hash(source, context, parent.title)
        if translator is svc._llm and svc._cache_repository:
            cached = svc._cache_repository.get_translation(parent.language, "English", key, version)
            if cached:
                try:
                    value = validate_translation_text(source, cached.translation)
                    body = cached.translation_hints if isinstance(cached.translation_hints, dict) else {}
                    hints = [HintGroup.model_validate(h) for h in body.get("hints", [])]
                    hints = normalize_hints(source, hints, require_group_reasons=False) if hints else []
                    return {"translation": value, "translation_hints": [h.model_dump() for h in hints], "alignment_metadata": None}
                except (ValueError, TypeError):
                    pass
        if translator is svc._llm and getattr(translator, "is_configured", True) is False:
            raise ProviderBudgetExceeded("Provider unavailable", code="provider_unavailable")
        if translator is svc._llm:
            self.budget(parent.owner_id)
        check()
        result = asyncio.run(translator.translate_text_async(title=parent.title, context=context,
            target_sentence=source, owner_id=parent.owner_id, source_language=parent.language))
        result = SentenceTranslation.model_validate(result)
        validate_translation_text(source, result.translation)
        # Raw Azure translation is cached by its adapter before optional derivation.
        # LLM cache is a replay checkpoint independent of learning-data publication.
        if translator is svc._llm and svc._cache_repository:
            svc._cache_repository.store_translation(parent.language, "English", key, result.translation,
                {"hints": [h.model_dump() for h in result.translation_hints], "quality_policy": getattr(result, "quality_policy", None)}, version)
        usage = getattr(result, "usage", None)
        if usage is not None and svc._cache_repository and getattr(svc._llm, "usage_recorded_at_transport", False) is not True:
            prompt = getattr(usage, "input_tokens", 0) or 0
            completion = getattr(usage, "output_tokens", 0) or 0
            if prompt + completion:
                svc._cache_repository.record_usage(parent.owner_id, getattr(result, "provider", "unknown"),
                    getattr(result, "model", "unknown"), prompt, completion, prompt + completion, 0)
        check()
        return result.model_dump(include={"translation", "translation_hints", "alignment_metadata"})
