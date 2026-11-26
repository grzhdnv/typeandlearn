"""Domain service for text retrieval, upload, and deletion workflows."""

import concurrent.futures
from contextvars import copy_context
import logging
import hashlib
import json
import threading
import unicodedata
from itertools import groupby
from typing import Callable, Optional

from schemas.imports import SourceImport
from core.metadata import normalize_category, normalize_optional_metadata
from models.cache import compute_translation_hash
from models.texts import PracticeSentenceRecord, SentenceRecord, TextRecord, WordFrequencyRecord
from repositories.cache_repository import CacheRepository, DailyBudgetExceededError
from repositories.job_repository import JobRepository, LeaseLostError
from repositories.text_repository import TextRepository
from schemas.texts import AlignmentMetadata, Readiness, WorkItem, AnnotationUpdateRequest, HintGroup, Paragraph, PracticeSentence, Sentence, TextData, TextTitle, TextUpdateRequest, TopWord
from core.llm_context import llm_text_id, llm_capacity_wait, llm_check_active
from services.enrichment_errors import enrichment_failure_message
from services.hint_validation import normalize_hints
from services.intake_headers import HEADER_POLICY, local_headers, confirmed_headers, could_have_headers
from schemas.quality import GENERATION_POLICY_VERSION
from schemas.optional_hints import validate_translation_text
from services.dictionary_service import DictionaryService, DictionaryOutcome
from services.llm_service import LlmService
from services.azure_translation_service import AzureTranslationService
from services.azure_alignment import TranslationNeedsReview
from services.preprocessing_service import PreprocessingService
from services.word_selection import EXERCISE_SEED_LIMIT, select_top_words
from services.translation_batches import BatchSentence, CACHE_SUFFIX, paragraph_context
from services.translation_context import CACHE_SUFFIX as FOCUSED_CACHE_SUFFIX, nearby_context


logger = logging.getLogger(__name__)

class TextService:
    """Coordinate repository persistence with NLP-backed preprocessing and generation."""

    def __init__(
        self,
        repository: TextRepository,
        llm: LlmService,
        preprocessing: PreprocessingService,
        dictionary: DictionaryService,
        job_repository: Optional[JobRepository] = None,
        cache_repository: Optional[CacheRepository] = None,
        daily_token_limit: int = 50_000,
        prompt_version: str = "v1",
        translation_concurrency: int = 3,
        translation_engine: AzureTranslationService | None = None,
        durable_workflow: bool = True,
    ) -> None:
        """Bind storage, generation, caching, and background job dependencies."""
        self.durable_workflow = durable_workflow
        self._repository = repository
        self._llm = llm
        self._translation_engine = translation_engine
        self._preprocessing = preprocessing
        self._dictionary = dictionary
        self._job_repository = job_repository
        self._cache_repository = cache_repository
        self._daily_token_limit = daily_token_limit
        self._prompt_version = prompt_version
        if not 1 <= translation_concurrency <= 15:
            raise ValueError("Translation concurrency must be between 1 and 15")
        self._translation_concurrency = translation_concurrency
        self.priority_hint_checkpoint: Callable[[], None] | None = None

    @staticmethod
    def _effective_stage(record: TextRecord) -> str:
        """Derive the enrichment stage, preferring terminal status over stale stage values."""
        if record.status in ("processed", "completed"):
            return "completed"
        if record.status == "failed":
            return "failed"
        return record.enrichment_stage or "queued"

    def _build_text_data(
        self,
        record: TextRecord,
        sentence_records: list[SentenceRecord],
        practice_records: list[PracticeSentenceRecord],
        top_words: list[TopWord] | None = None,
    ) -> TextData:
        """Reconstruct the nested API response from flat database records."""

        hint_statuses = self._repository.hint_statuses(record.id, record.owner_id) if record.id is not None else {}
        def hint_status(hints, kind, sentence_id, metadata):
            pending = hint_statuses.get((kind, sentence_id))
            if pending in {"queued", "generating", "failed"} and (not hints or
                    (metadata and metadata.get("mode") != "manual" and metadata.get("review_reason") != "manual_edit" and (
                        metadata.get("mode") in {"partial", "unavailable"} or
                        metadata.get("derivation_version", "").startswith("de-alignment-") or
                        metadata.get("derivation_version") == "semantic-hints-v1" or
                        any(h.get("available", True) and not h.get("alignment") for h in hints)))):
                return pending
            if metadata and metadata.get("mode") in {"partial", "unavailable"}:
                return metadata["mode"]
            if not hints:
                return hint_statuses.get((kind, sentence_id), "missing")
            usable = sum(bool(h.get("available", True) and h.get("hint", "").strip()) for h in hints)
            return "ready" if usable == len(hints) else "partial" if usable else "unavailable"

        paragraphs = []
        # Group sentences by paragraph_index
        for p_idx, s_group in groupby(
            sentence_records, key=lambda s: s.paragraph_index
        ):
            sentences = []
            for s in s_group:
                hints = s.translation_hints or []
                if isinstance(hints, dict):
                    hints = [{"words": [k], "hint": v} for k, v in hints.items()]

                sentences.append(
                    Sentence(
                        index=s.sentence_index,
                        hint_status=hint_status(hints, "original", s.id, s.alignment_metadata),
                        alignment_metadata=AlignmentMetadata.model_validate(s.alignment_metadata) if s.alignment_metadata else None,
                        text=s.original_text,
                        translation=s.translation or "",
                        translation_hints=[HintGroup(**h) for h in hints] if hints else [],
                    )
                )
            paragraphs.append(Paragraph(index=p_idx, sentences=sentences))

        practice_sentences = []
        for p in practice_records:
            hints = p.translation_hints or []
            if isinstance(hints, dict):
                hints = [{"words": [k], "hint": v} for k, v in hints.items()]
                
            practice_sentences.append(
                PracticeSentence(
                    index=p.sentence_index,
                    hint_status=hint_status(hints, "generated", p.id, p.alignment_metadata),
                    alignment_metadata=AlignmentMetadata.model_validate(p.alignment_metadata) if p.alignment_metadata else None,
                    sentence=p.sentence,
                    translation=p.translation,
                    translation_hints=[HintGroup(**h) for h in hints] if hints else [],
                )
            )

        work = []
        if (record.intake_options or {}).get("durable_workflow") and self._job_repository and record.id is not None:
            from repositories.workflow_repository import WorkflowRepository
            jobs = WorkflowRepository.project(record, self._job_repository.load_jobs_by_text(record.id, record.owner_id))
            sentence_numbers = {s.id: index for index, s in enumerate(sentence_records)}
            work = [{"sentence_number": sentence_numbers.get(j.payload.get("sentence_id")), "id": j.id, "operation": j.task_type, "state": j.status,
                "sentence_id": j.payload.get("sentence_id"), "exercise_index": j.payload.get("index"),
                "retry_at": j.retry_at.isoformat() + ("Z" if j.retry_at.tzinfo is None else "") if j.retry_at else None,
                "error_code": j.error_code, "message": j.error_message, "attempts": j.attempt_count}
                for j in jobs]

        stage = self._effective_stage(record)

        originals = [sentence for paragraph in paragraphs for sentence in paragraph.sentences]
        translated = sum(bool(sentence.translation.strip()) for sentence in originals)
        hints_ready = sum(sentence.hint_status == "ready" for sentence in originals)
        hints_available = sum(sentence.hint_status in {"ready", "partial"} for sentence in originals)
        optional = record.optional_work or {}
        readiness = {
            "source": "ready" if originals else "pending",
            "translations": "ready" if originals and translated == len(originals) else "partial" if translated else "pending",
            "hints": "ready" if originals and hints_ready == len(originals) else "partial" if hints_available else
                     "unavailable" if originals and all(s.hint_status == "unavailable" for s in originals) else "pending",
            "exercises": optional.get("exercises", {"status": "ready" if practice_records else "unknown"}),
            "dictionary": optional.get("dictionary", {"status": "unknown"}),
        }
        return TextData(
            work=[WorkItem.model_validate(item) for item in work],
            workflow_paused=bool((record.intake_options or {}).get("workflow_paused")),
            readiness=Readiness.model_validate(readiness),
            id=record.id,
            source_text=record.source_text,
            source_import=(record.intake_options or {}).get("source_import"),
            title=record.title,
            status=record.status,
            language=record.language,
            difficulty_level=record.difficulty_level,
            author=record.author,
            category=record.category,
            word_count=record.word_count,
            completed_sentences=record.completed_sentences,
            total_sentences=record.total_sentences,
            estimated_time_minutes=record.estimated_time_minutes,
            completed_sentence_indices=record.completed_sentence_indices or [],
            original_paragraphs=paragraphs,
            practice_sentences=practice_sentences,
            top_words=top_words or [],
            enrichment_stage=stage,
            error_message=record.error_message,
        )

    def get_all(self, owner_id: str) -> list[TextData]:
        """Return all stored text entries for an owner."""
        records = self._repository.load_all_texts(owner_id)
        results = []
        for record in records:
            if record.id is None:
                continue
            s_records = self._repository.load_sentences(record.id, owner_id)
            p_records = self._repository.load_practice_sentences(record.id, owner_id)
            results.append(self._build_text_data(record, s_records, p_records))
        return results

    def get_titles(self, owner_id: str) -> list[TextTitle]:
        """Return database-backed title metadata for text selection."""
        records = self._repository.load_titles(owner_id)
        active_work = {}
        for record in records:
            if record.id is not None and self._job_repository and (record.intake_options or {}).get("durable_workflow"):
                from repositories.workflow_repository import WorkflowRepository
                jobs = WorkflowRepository.project(record, self._job_repository.load_jobs_by_text(record.id, owner_id))
                active_work[record.id] = any(j.status in {"pending", "leased", "retry_at"} or
                    (j.status == "waiting_for_budget" and j.retry_at is not None) for j in jobs)

        return [
            TextTitle(
                id=str(record.id),
                has_active_work=active_work.get(record.id, False),
                title=record.title,
                status=record.status,
                language=record.language,
                difficulty_level=record.difficulty_level,
                author=record.author,
                category=record.category,
                word_count=record.word_count,
                completed_sentences=record.completed_sentences,
                total_sentences=record.total_sentences,
                estimated_time_minutes=record.estimated_time_minutes,
                enrichment_stage=self._effective_stage(record),
                error_message=record.error_message,
            ) 
            for record in records
        ]

    def get_one(self, text_id: str, owner_id: str) -> TextData:
        """Return one text entry by its database ID and owner ID."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        record = self._repository.load_one_text(tid, owner_id)
        if record is None or record.id is None:
            raise IndexError("Text not found")

        s_records = self._repository.load_sentences(record.id, owner_id)
        p_records = self._repository.load_practice_sentences(record.id, owner_id)
        frequencies = self._repository.load_word_frequencies(record.id, owner_id)
        top_words = select_top_words(frequencies, learned=self._repository.load_learned_words(owner_id, record.language))
        language_counts = self._repository.load_language_word_counts(
            owner_id, record.language, [word.word for word in top_words]
        )
        definitions = self._repository.load_definitions(owner_id, record.language)
        for word in top_words:
            word.translation = definitions.get(word.word, word.translation)
            word.language_count = language_counts.get(word.word, 0)

        return self._build_text_data(record, s_records, p_records, top_words)

    def upload(
        self,
        text: str,
        owner_id: str,
        language: str | None = None,
        title: str | None = None,
        difficulty_level: str | None = None,
        author: str | None = None,
        category: str | None = None,
        filtering_method: str = "spacy",
        source_import: SourceImport | None = None,
        submission_id: str | None = None,
    ) -> TextRecord:
        """Persist immutable source and its durable job without NLP or provider work."""
        languages = {
            name.lower(): name
            for name in ("German", "French", "Italian", "Spanish", "English")
        }
        final_language = languages.get((language or "").strip().lower())
        if language and final_language is None:
            raise ValueError("Choose German, French, Italian, Spanish, or English")
        if final_language is None and getattr(self._llm, "is_configured", True) is False:
            raise ValueError(
                "Choose German, French, Italian, Spanish, or English when automatic language detection is unavailable."
            )
        if filtering_method not in {"spacy", "llm"}:
            raise ValueError("Choose spaCy or AI word filtering")
        if not text.strip():
            raise ValueError("Text cannot be empty")
        author = normalize_optional_metadata(author)
        category = normalize_category(category)
        provided = {
            "language": final_language,
            "title": title,
            "difficulty_level": difficulty_level,
            "author": author,
            "category": category,
        }
        missing = [name for name, value in provided.items() if not value]
        identity = {**provided, "text": text, "filtering_method": filtering_method,
                    "source_import": source_import.model_dump() if source_import else None}
        record = TextRecord(
            submission_id=submission_id,
            submission_hash=hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest() if submission_id else None,
            owner_id=owner_id,
            source_text=text,
            intake_options={
                "durable_workflow": self.durable_workflow,
                "workflow_revision": __import__("uuid").uuid4().hex,
                "source_import": source_import.model_dump() if source_import else None,
                "prepared": False,
                "header_policy": HEADER_POLICY,
                "intake_title": title,
                "intake_author": author,
                "metadata_done": not missing,
                "missing_metadata": missing,
                "filtering_method": filtering_method,
                "words_pending": True,
            },
            title=title or "[Untitled]",
            language=final_language or "Unknown",
            difficulty_level=difficulty_level or "Unrated",
            author=author,
            category=category,
            status="processing",
            enrichment_stage="queued",
        )
        record, _ = self._repository.save_text_with_job(
            record,
            "prepare_text" if self.durable_workflow else "process_text",
            {"filtering_method": filtering_method},
            [],
            [],
        )
        return record

    @staticmethod
    def _practice_source(record: TextRecord) -> str:
        source = record.source_text or ""
        options = record.intake_options or {}
        offset = options.get("practice_body_start", 0) if options.get("header_policy") == HEADER_POLICY else 0
        return source[offset:] if type(offset) is int and 0 <= offset < len(source) else source

    def _prepare_intake(
        self, record: TextRecord, check_lease: Callable[[], None], *, defer_optional_metadata: bool = False
    ) -> TextRecord:
        """Resume persisted preparation checkpoints; never resegment playable sentences."""
        if record.id is None or record.intake_options is None:
            return record  # Existing pre-queue libraries already contain sentence rows.
        text_id, owner_id = record.id, record.owner_id
        options = record.intake_options
        source = record.source_text
        if source is None:
            source = " ".join(
                s.original_text for s in self._repository.load_sentences(text_id, owner_id)
            )
        languages = {
            name.lower(): name
            for name in ("German", "French", "Italian", "Spanish", "English")
        }

        header_policy = options.get("header_policy") == HEADER_POLICY
        local = local_headers(source, options.get("intake_title"), options.get("intake_author")) if header_policy else local_headers("")
        body_start = options.get("practice_body_start", local.body_start) if header_policy else 0
        defer_for_headers = (header_policy and not options.get("prepared") and not options.get("headers_checked")
                             and not body_start and could_have_headers(source) and not options.get("metadata_done")
                             and getattr(self._llm, "is_configured", True) is not False)

        if defer_optional_metadata:
            local_values = {}
            missing = options.get("missing_metadata", [])
            if local.title and "title" in missing and record.title == "[Untitled]":
                local_values["title"] = local.title
            if local.author and "author" in missing and record.author is None:
                local_values["author"] = local.author
            if local_values:
                record = self._repository.apply_metadata(text_id, owner_id, local_values)
                options = record.intake_options or {}

        def prepare(current: TextRecord) -> TextRecord:
            check_lease()
            current = self._repository.update_processing_state(
                text_id, owner_id, "processing", "preprocessing"
            )
            paragraphs, words = self._preprocessing.process_text(
                source[body_start:],
                current.language,
                (current.intake_options or {}).get("filtering_method", "spacy"),
            )
            sentences = [
                SentenceRecord(
                    owner_id=owner_id,
                    text_id=text_id,
                    paragraph_index=p["index"],
                    sentence_index=s["index"],
                    original_text=s["text"],
                    translation="",
                    translation_hints=[],
                    status="pending",
                )
                for p in paragraphs
                for s in p["sentences"]
            ]
            if not sentences:
                raise ValueError("Text must contain at least one practiceable sentence")
            frequencies = [
                WordFrequencyRecord(owner_id=owner_id, text_id=text_id, **word)
                for word in words
            ]
            check_lease()
            return self._repository.save_preparation(
                text_id,
                owner_id,
                current.language,
                frequencies,
                sentences=sentences,
                words_pending=False,
                practice_body_start=body_start if header_policy else None,
            )

        # Explicit language enables original practice before optional metadata waits.
        if not options.get("prepared") and record.language.lower() in languages and not defer_for_headers:
            record = prepare(record)
        options = record.intake_options or {}
        if not options.get("metadata_done") and not (defer_optional_metadata and record.language.lower() in languages and not defer_for_headers):
            check_lease()
            record = self._repository.update_processing_state(
                text_id, owner_id, "processing", "analyzing_metadata"
            )
            values = {}
            metadata_failure = None
            try:
                metadata = self._llm.extract_metadata(source, owner_id=owner_id)
                values = metadata.model_dump()
                inferred_language = languages.get(
                    str(values.get("language", "")).strip().lower()
                )
                if inferred_language:
                    values["language"] = inferred_language
                else:
                    values.pop("language", None)
            except Exception as error:
                metadata_failure = enrichment_failure_message(error)
                logger.info("Optional metadata unavailable for text %s", text_id)
            check_lease()
            latest = self._repository.load_one_text(text_id, owner_id)
            if latest is None:
                raise LeaseLostError("Text was deleted during preparation")
            if latest.language.lower() not in languages and not values.get("language"):
                raise ValueError(
                    "Language detection was unavailable. " + (metadata_failure + " " if metadata_failure else "")
                    + "Choose German, French, Italian, Spanish, or English in the text metadata, then retry enrichment. Your source is saved."
                )
            if header_policy:
                # Clear local bylines are source evidence, including when optional AI fails.
                if local.title:
                    values["title"] = local.title
                if local.author:
                    values["author"] = local.author
                if not (latest.intake_options or {}).get("prepared") and not (latest.intake_options or {}).get("headers_checked"):
                    if not body_start:
                        boundary = confirmed_headers(source, values.get("title"), values.get("author"), values.get("header_lines", []))
                        body_start = boundary.body_start
            record = self._repository.apply_metadata(
                text_id, owner_id, values, inferred=True,
                practice_body_start=body_start if header_policy else None,
            )
        if record.language.lower() not in languages:
            raise ValueError(
                "Language detection was unavailable. Choose German, French, Italian, Spanish, or English in the text metadata, then retry enrichment. Your source is saved."
            )
        if not (record.intake_options or {}).get("prepared"):
            record = prepare(record)
        if (record.intake_options or {}).get("words_pending"):
            check_lease()
            record = self._repository.update_processing_state(
                text_id, owner_id, "processing", "filtering_words"
            )
            method = (record.intake_options or {}).get("filtering_method", "spacy")
            _, words = self._preprocessing.process_text(source[body_start:], record.language, method)
            check_lease()
            record = self._repository.save_preparation(
                text_id,
                owner_id,
                record.language,
                [
                    WordFrequencyRecord(owner_id=owner_id, text_id=text_id, **word)
                    for word in words
                ],
            )
        return record

    def delete(self, text_id: str, owner_id: str) -> TextData:
        """Delete and return one text entry by its database ID and owner ID."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        # Load it first so we can return the deleted data to the frontend
        record = self._repository.load_one_text(tid, owner_id)
        if record is None or record.id is None:
            raise IndexError("Text not found")

        s_records = self._repository.load_sentences(record.id, owner_id)
        p_records = self._repository.load_practice_sentences(record.id, owner_id)
        data_to_return = self._build_text_data(record, s_records, p_records)

        self._repository.delete_text(tid, owner_id)
        return data_to_return

    def regenerate_words(
        self, text_id: str, owner_id: str, filtering_method: str = "spacy"
    ) -> TextData:
        """Regenerate word frequencies and trigger practice sentence regeneration."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        record = self._repository.load_one_text(tid, owner_id)
        if record is None or record.id is None:
            raise IndexError("Text not found")

        if filtering_method not in {"spacy", "llm"}:
            raise ValueError("Choose spaCy or AI word filtering")
        self._repository.queue_enrichment(
            record.id, owner_id, filtering_method=filtering_method
        )

        return self.get_one(text_id, owner_id)

    def update_progress(
        self, text_id: str, sentence_index: int, owner_id: str
    ) -> TextRecord:
        """Update the completed sentences count for a text by tracking unique completed indices."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        return self._repository.update_progress(tid, owner_id, sentence_index)

    def reset_progress(self, text_id: str, owner_id: str) -> TextRecord:
        """Reset the completed sentences count for a text."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        return self._repository.update_progress(tid, owner_id)

    def update_annotations(self, text_id: str, payload: AnnotationUpdateRequest, owner_id: str) -> TextData:
        self._repository.update_annotations(int(text_id), owner_id, payload)
        return self.get_one(text_id, owner_id)

    def update_metadata(
        self, text_id: str, payload: TextUpdateRequest, owner_id: str
    ) -> TextData:
        """Update language and/or difficulty level of a text."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        record = self._repository.load_one_text(tid, owner_id)
        if record is None or record.id is None:
            raise IndexError("Text not found")

        # Explicit null/blank clears descriptive fields; omitted fields stay untouched.
        values = payload.model_dump(exclude_unset=True)
        values = {name: value for name, value in values.items()
                  if value is not None or name in {"author", "category"}}
        if values.get("language") is not None:
            languages = {
                name.lower(): name
                for name in ("German", "French", "Italian", "Spanish", "English")
            }
            language_value = values["language"]
            assert language_value is not None
            language = languages.get(language_value.strip().lower())
            if language is None:
                raise ValueError("Choose German, French, Italian, Spanish, or English")
            values["language"] = language
        self._repository.apply_metadata(tid, owner_id, values)
        return self.get_one(text_id, owner_id)

    def process_pending_text(self, text_id: int, owner_id: str, *, ensure_lease: Callable[[], None] | None = None) -> None:
        """Associate every preparation/translation/drill request with its source."""
        token = llm_text_id.set(text_id)
        wait_lock = threading.Lock()
        waiters = 0
        resume_stage = "translating"

        def capacity_wait(waiting: bool) -> None:
            nonlocal waiters, resume_stage
            with wait_lock:
                if ensure_lease:
                    ensure_lease()
                current = self._repository.load_one_text(text_id, owner_id)
                if current is None or current.status != "processing":
                    return
                if waiting:
                    if waiters == 0:
                        resume_stage = current.enrichment_stage or "translating"
                        self._repository.update_processing_state(text_id, owner_id, "processing", "waiting_for_capacity")
                    waiters += 1
                else:
                    waiters = max(0, waiters - 1)
                    if waiters == 0 and current.enrichment_stage == "waiting_for_capacity":
                        self._repository.update_processing_state(text_id, owner_id, "processing", resume_stage)

        def check_active() -> None:
            if ensure_lease:
                ensure_lease()
            if self._repository.load_one_text(text_id, owner_id) is None:
                raise LeaseLostError("Text was deleted while waiting for provider capacity")

        wait_token = llm_capacity_wait.set(capacity_wait)
        active_token = llm_check_active.set(check_active)
        try:
            self._process_pending_text(text_id, owner_id, ensure_lease=ensure_lease)
        finally:
            llm_check_active.reset(active_token)
            llm_capacity_wait.reset(wait_token)
            llm_text_id.reset(token)

    def _process_pending_text(self, text_id: int, owner_id: str, *, ensure_lease: Callable[[], None] | None = None) -> None:
        loaded = self._repository.load_one_text(text_id, owner_id)
        if not loaded or loaded.status not in {"processing", "failed"}:
            return
        record: TextRecord = loaded
            
        check_lease = ensure_lease or (lambda: None)
        try:
            check_lease()
            record = self._prepare_intake(record, check_lease)
            translator = self._translation_engine if self._translation_engine and record.language.lower() == "german" else self._llm
            if getattr(translator, "is_configured", True) is False:
                raise RuntimeError("AI enrichment is unavailable. Configure a provider key to enable translations and generated drills; original-text practice is available.")
            record = self._repository.update_processing_state(text_id, owner_id, "processing", "translating")

            s_records = self._repository.load_sentences(text_id, owner_id)
            
            # Keep discourse context in a bounded request, independent of stored annotations.
            sample = LlmService._source_sample(
                self._practice_source(record) or "\n".join(s.original_text for s in s_records), 4000
            )
            translation_context = sample.get("text", "") or "\n…\n".join(sample.get("excerpts", []))

            # 1. Translate sentences
            total_sentences = len(s_records)
            processed_count = sum(1 for s in s_records if s.status == "processed")
            
            logger.info(f"Processing text {text_id}: {processed_count}/{total_sentences} sentences saved.")
            
            import asyncio
            
            translation_failures: list[str] = []
            review_failures: list[str] = []

            async def _translate_all():
                sem = asyncio.Semaphore(self._translation_concurrency)
                batching = getattr(translator, "supports_sentence_batches", False) is True
                paragraphs: dict[int, str] = {}
                for sentence in s_records:
                    paragraphs.setdefault(sentence.paragraph_index, "")
                    paragraphs[sentence.paragraph_index] += (" " if paragraphs[sentence.paragraph_index] else "") + sentence.original_text
                contexts = {p: LlmService._input_json({"document": translation_context,
                            "paragraph": paragraph_context(body)}) for p, body in paragraphs.items()}
                source_sentences = [s.original_text for s in s_records]
                local_contexts = {s.id: nearby_context(source_sentences, index)
                                  for index, s in enumerate(s_records)}
                cache_version = self._prompt_version + (CACHE_SUFFIX if batching else FOCUSED_CACHE_SUFFIX + ":translation-only-v2")

                async def record_usage(result):
                    usage = getattr(result, "usage", None)
                    if self._cache_repository and usage is not None and getattr(self._llm, "usage_recorded_at_transport", False) is not True:
                        prompt_tokens = getattr(usage, "input_tokens", None)
                        if prompt_tokens is None:
                            prompt_tokens = getattr(usage, "request_tokens", 0) or 0
                        completion_tokens = getattr(usage, "output_tokens", None)
                        if completion_tokens is None:
                            completion_tokens = getattr(usage, "response_tokens", 0) or 0
                        total_tokens = getattr(usage, "total_tokens", 0) or (prompt_tokens + completion_tokens)

                        if total_tokens > 0:
                            spec = getattr(self._llm, "model_name", getattr(self._llm, "_model_name", "unknown"))
                            provider, model = spec.split(":", 1) if ":" in spec else ("unknown", spec)
                            provider = getattr(result, "provider", provider)
                            model = getattr(result, "model", model)
                            est_cost = getattr(result, "estimated_cost_usd", 0.0)
                            await asyncio.to_thread(
                                self._cache_repository.record_usage,
                                owner_id=owner_id,
                                provider=provider,
                                model=model,
                                prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens,
                                total_tokens=total_tokens,
                                estimated_cost_usd=est_cost,
                            )

                async def _translate_and_update(s, idx, supplied=None, cache_only=False):
                    check_lease()
                    if s.status != "pending":
                        return

                    context = contexts[s.paragraph_index] if batching else local_contexts[s.id]
                    sentence_hash = compute_translation_hash(s.original_text, context, record.title)

                    # Check translation cache before invoking LLM
                    if self._cache_repository and supplied is None and translator is self._llm:
                        cached = await asyncio.to_thread(
                            self._cache_repository.get_translation,
                            source_language=record.language,
                            target_language="English",
                            sentence_hash=sentence_hash,
                            prompt_version=cache_version,
                        )
                        if cached:
                            cache_body = cached.translation_hints
                            hints = cache_body.get("hints", []) if isinstance(cache_body, dict) else []
                            try:
                                if not isinstance(cache_body, dict) or cache_body.get("quality_policy") != GENERATION_POLICY_VERSION:
                                    raise ValueError("Cache uses a different generation policy")
                                if not isinstance(hints, list) or not cached.translation.strip():
                                    raise ValueError("Invalid cached translation")
                                if not batching:
                                    validate_translation_text(s.original_text, cached.translation)
                                validated_hints = (normalize_hints(
                                    s.original_text, [HintGroup.model_validate(h) for h in hints], require_group_reasons=False
                                ) if hints else [])
                            except (ValueError, TypeError):
                                logger.info("Ignoring invalid translation cache for sentence %s.", s.id)
                            else:
                                s.translation = cached.translation
                                s.translation_hints = [h.model_dump() for h in validated_hints]
                                s.status = "processed"
                                check_lease()
                                await asyncio.to_thread(self._repository.update_sentence, s)
                                logger.info(f"Translation cache hit for sentence {s.id}.")
                                return

                    if cache_only:
                        return

                    # Already generated valid outputs must save even if that call
                    # consumed the remaining budget. Admission guarded the request.
                    if self._cache_repository and supplied is None and translator is self._llm:
                        has_budget = await asyncio.to_thread(
                            self._cache_repository.check_daily_budget,
                            owner_id=owner_id,
                            daily_limit=self._daily_token_limit,
                        )
                        if not has_budget:
                            logger.info(f"  [ERROR] Daily token budget of {self._daily_token_limit} exceeded for owner {owner_id}")
                            raise DailyBudgetExceededError(
                                f"Daily token budget of {self._daily_token_limit} exceeded for owner {owner_id}"
                            )
                        
                    logger.info(f"Translating sentence {s.id}.")
                    async with sem:
                        check_lease()
                        try:
                            result = supplied
                            if result is None:
                                result = await (self._llm.translate_sentence_async if batching else translator.translate_text_async)(
                                    title=record.title,
                                    context=context,
                                    target_sentence=s.original_text,
                                    owner_id=owner_id,
                                    source_language=record.language,
                                )

                            if supplied is not None:
                                if not result.translation.strip():
                                    raise ValueError("Batch translation cannot be empty")
                                # Validate against the actual destination row too,
                                # before any persistence or cache write.
                                result.translation_hints = normalize_hints(
                                    s.original_text, result.translation_hints, require_group_reasons=False)
                            if not batching:
                                validate_translation_text(s.original_text, result.translation)
                            s.translation = result.translation
                            s.alignment_metadata = result.alignment_metadata.model_dump() if result.alignment_metadata else None
                            s.translation_hints = [hg.model_dump() for hg in result.translation_hints]
                            s.status = "processed"
                            check_lease()
                            await asyncio.to_thread(self._repository.update_sentence, s)
                            logger.info(f"Saved translation for sentence {s.id}.")

                            # Store translation in cache
                            if self._cache_repository and translator is self._llm:
                                await asyncio.to_thread(
                                    self._cache_repository.store_translation,
                                    source_language=record.language,
                                    target_language="English",
                                    sentence_hash=sentence_hash,
                                    translation=result.translation,
                                    translation_hints={"hints": s.translation_hints,
                                                       "quality_policy": getattr(result, "quality_policy", None)},
                                    prompt_version=cache_version,
                                )

                            await record_usage(result)
                            if self.priority_hint_checkpoint:
                                await asyncio.to_thread(self.priority_hint_checkpoint)
                        except (DailyBudgetExceededError, LeaseLostError):
                            raise
                        except Exception as error:
                            if isinstance(error, TranslationNeedsReview):
                                review_failures.append(str(error))
                            detail = enrichment_failure_message(error)
                            if detail:
                                translation_failures.append(detail)
                            logger.info(f"Translation attempt failed for sentence {s.id}; use retry enrichment to try again.")

                if not batching:
                    await asyncio.gather(*[_translate_and_update(s, idx) for idx, s in enumerate(s_records, start=1)])
                    return

                # Cache hits and already completed sentences never enter a batch.
                # Keep full paragraph context even when only some sentences need work.
                for idx, sentence in enumerate(s_records, start=1):
                    await _translate_and_update(sentence, idx, cache_only=True)
                # Stored sentence_index restarts within EACH paragraph. Use a
                # document-global ordinal over the complete frozen sentence list,
                # including completed/cache-hit rows, so retry IDs stay unique/stable.
                records = dict(enumerate(s_records))
                pending = [BatchSentence(index, s.paragraph_index, s.original_text)
                           for index, s in records.items() if s.status == "pending"]
                batches = self._llm.plan_translation_batches(pending, record.title, translation_context,
                                                            paragraphs, record.language)

                async def translate_batch(items):
                    check_lease()
                    if len(items) == 1:
                        sentence = records[items[0].sentence_id]
                        await _translate_and_update(sentence, sentence.sentence_index + 1)
                        return
                    try:
                        async with sem:
                            check_lease()
                            if self._cache_repository and not self._cache_repository.check_daily_budget(owner_id, self._daily_token_limit):
                                raise DailyBudgetExceededError("Daily application token budget exhausted")
                            outcome = await self._llm.translate_batch_async(
                                title=record.title, context=translation_context, items=items,
                                paragraphs=paragraphs, owner_id=owner_id, source_language=record.language)
                    except (DailyBudgetExceededError, LeaseLostError):
                        raise
                    except Exception as error:
                        # A transport/malformed-response failure stays pending for normal
                        # retry enrichment. Do not fan an outage into N singleton calls.
                        detail = enrichment_failure_message(error)
                        if detail:
                            translation_failures.append(detail)
                        logger.info("Translation batch failed; its %s sentences remain pending.", len(items))
                        return
                    # The transport normally records this once. Compatibility
                    # adapters without transport accounting record aggregate usage here.
                    await record_usage(outcome)
                    # Save every valid item before retrying only missing/invalid ones.
                    for item in items:
                        result = outcome.translations.get(item.sentence_id)
                        if result is not None:
                            await _translate_and_update(records[item.sentence_id], item.sentence_id + 1, supplied=result)
                    for item in items:
                        if item.sentence_id not in outcome.translations:
                            await _translate_and_update(records[item.sentence_id], item.sentence_id + 1)

                await asyncio.gather(*(translate_batch(batch) for batch in batches))

            asyncio.run(_translate_all())
            if any(sentence.status != "processed" for sentence in s_records):
                if review_failures:
                    raise TranslationNeedsReview(review_failures[0] + " Other completed translations are saved.")
                detail = translation_failures[0] + " " if translation_failures else ""
                raise RuntimeError("Some sentences could not be translated. " + detail
                                   + "Your source and completed translations are saved; original-text practice is available.")

            self.queue_background_hints(text_id, owner_id)

            # 2. Generate Practice Sentences
            check_lease()
            record = self._repository.update_processing_state(text_id, owner_id, "processing", "generating_practice")

            frequencies = self._repository.load_word_frequencies(text_id, owner_id)
            learned_words = self._repository.load_learned_words(owner_id, record.language)
            selected_words = select_top_words(frequencies, EXERCISE_SEED_LIMIT, learned_words)
            top_words = [word.word for word in selected_words]
            
            if getattr(self._llm, "is_configured", True) is not False and top_words and (not self._repository.load_practice_sentences(text_id, owner_id)
                              or (record.intake_options or {}).get("regenerate_practice")
                              or ((record.optional_work or {}).get("exercises") or {}).get("status") == "failed"):
                check_lease()
                self._repository.save_optional_work(text_id, owner_id, "exercises", "pending")
                logger.info(f"Generating drills for text {text_id} using {len(top_words)} seed words.")
                try:
                    if self._cache_repository and not self._cache_repository.check_daily_budget(owner_id, self._daily_token_limit):
                        raise DailyBudgetExceededError("Daily application token budget exhausted")
                    import asyncio
                    learning_context = self._exercise_learning_context(record, s_records, frequencies, learned_words, top_words)
                    def checkpoint(state: dict) -> None:
                        check_lease()
                        self._repository.save_exercise_checkpoint(text_id, owner_id, record.language, state)
                    practice_result = asyncio.run(self._llm.generate_practice_sentences_async(
                        top_words, owner_id=owner_id, source_language=record.language, learning_context=learning_context,
                        resume=(record.intake_options or {}).get("exercise_checkpoint"), checkpoint=checkpoint))
                    practice_usage = getattr(practice_result, "usage", None)

                    check_lease()
                    
                    practice_records = []
                    for idx, ps in enumerate(practice_result.sentences):
                        practice_records.append(
                            PracticeSentenceRecord(
                                owner_id=owner_id,
                                text_id=text_id,
                                sentence_index=idx,
                                sentence=ps.sentence,
                                translation=ps.translation,
                                alignment_metadata=ps.alignment_metadata.model_dump() if ps.alignment_metadata else None,
                                translation_hints=[hg.model_dump() for hg in ps.translation_hints]
                            )
                        )
                    self._repository.replace_practice_sentences(text_id, owner_id, practice_records)

                    if self._cache_repository and practice_usage is not None and getattr(self._llm, "usage_recorded_at_transport", False) is not True:
                        p_tokens = getattr(practice_usage, "input_tokens", None)
                        if p_tokens is None:
                            p_tokens = getattr(practice_usage, "request_tokens", 0) or 0
                        c_tokens = getattr(practice_usage, "output_tokens", None)
                        if c_tokens is None:
                            c_tokens = getattr(practice_usage, "response_tokens", 0) or 0
                        tot_tokens = getattr(practice_usage, "total_tokens", 0) or (p_tokens + c_tokens)
                        if tot_tokens > 0:
                            spec = getattr(self._llm, "structured_model_name", getattr(self._llm, "_structured_model_name", "unknown"))
                            provider, model = spec.split(":", 1) if ":" in spec else ("unknown", spec)
                            provider = getattr(practice_result, "provider", provider)
                            model = getattr(practice_result, "model", model)
                            est_cost = getattr(practice_result, "estimated_cost_usd", 0.0)
                            self._cache_repository.record_usage(
                                owner_id=owner_id,
                                provider=provider,
                                model=model,
                                prompt_tokens=p_tokens,
                                completion_tokens=c_tokens,
                                total_tokens=tot_tokens,
                                estimated_cost_usd=est_cost,
                            )
                    check_lease()
                    self._repository.save_optional_work(text_id, owner_id, "exercises", "ready")
                except LeaseLostError:
                    raise
                except Exception as error:
                    check_lease()
                    detail = enrichment_failure_message(error)
                    self._repository.save_optional_work(text_id, owner_id, "exercises", "failed",
                        "Practice drills could not be generated. " + (detail or "You can retry enrichment."))
            else:
                check_lease()
                existing_practice = self._repository.load_practice_sentences(text_id, owner_id)
                self._repository.save_optional_work(text_id, owner_id, "exercises", "ready" if existing_practice else "skipped")

            self.queue_background_hints(text_id, owner_id)

            # Dictionary repair shares the exact selection used by display and drills.
            check_lease()
            self._repository.save_optional_work(text_id, owner_id, "dictionary", "pending")
            try:
                outcome = self._fill_missing_definitions(record, select_top_words(frequencies, learned=learned_words), check_lease)
                check_lease()
                self._save_dictionary_outcome(record, outcome)
            except LeaseLostError:
                raise
            except Exception:
                check_lease()
                self._repository.save_optional_work(text_id, owner_id, "dictionary", "failed",
                    "Dictionary definitions could not be completed. You can repair the dictionary.")

            # 4. Mark text as fully processed
            check_lease()
            self._repository.update_processing_state(text_id, owner_id, "processed", "completed")
            logger.info(f"Finished processing text {text_id}.")
        except LeaseLostError:
            raise
        except Exception as err:
            check_lease()
            from services.preprocessing_service import MissingLanguageModelError
            known = isinstance(err, (ValueError, MissingLanguageModelError, DailyBudgetExceededError, TranslationNeedsReview))
            message = (enrichment_failure_message(err) if isinstance(err, DailyBudgetExceededError) else None)
            message = message or (str(err) if known or type(err) is RuntimeError else "Text preparation failed; your source is saved. Retry enrichment.")
            self._repository.update_processing_state(text_id, owner_id, "failed", "failed", message)
            raise

    @staticmethod
    def _exercise_learning_context(record, s_records, frequencies, learned_words, top_words):
        lexical_units = []
        other_units = []
        seen_units = set()
        seed_forms = {unicodedata.normalize("NFC", word).casefold() for word in top_words}
        source_learned_words = learned_words & {unicodedata.normalize("NFC", row.word) for row in frequencies}
        learned_forms = source_learned_words | {
            unicodedata.normalize("NFC", form["form"])
            for row in frequencies if unicodedata.normalize("NFC", row.word) in source_learned_words
            for form in row.forms or []
        }
        for sentence in s_records:
            for hint in sentence.translation_hints or []:
                words = hint.get("words", [])
                meaning = hint.get("hint", "")
                key = (tuple(words), meaning)
                if words and all(unicodedata.normalize("NFC", word) in learned_forms for word in words):
                    continue
                if words and meaning and key not in seen_units:
                    seen_units.add(key)
                    unit = {"words": words, "meaning": meaning}
                    relevant = len(words) > 1 or any(unicodedata.normalize("NFC", word).casefold() in seed_forms for word in words)
                    (lexical_units if relevant else other_units).append(unit)
        lexical_units.extend(other_units)
        return {
            "source": LlmService._source_sample(TextService._practice_source(record) or " ".join(s.original_text for s in s_records), 4000),
            "target_reading_level": record.difficulty_level,
            "lexical_units": lexical_units[:20],
            "learned_words": sorted(source_learned_words),
        }

    def queue_background_hints(self, text_id: int, owner_id: str) -> None:
        if self._job_repository:
            self._repository.queue_hints(text_id, owner_id)

    def request_hints(self, text_id: int, owner_id: str, target_type: str, sentence_index: int,
                      retry: bool = False) -> None:
        self._repository.queue_hints(text_id, owner_id, target_type=target_type,
                                     sentence_index=sentence_index, retry=retry)

    def process_hints(self, text_id: int, owner_id: str, payload: dict,
                      ensure_lease: Callable[[], None]) -> None:
        import asyncio
        ensure_lease()
        snapshot = self._repository.hint_snapshot(text_id, owner_id, payload)
        if snapshot is None:
            return
        source, translation, language = snapshot
        # Teaching annotations are semantic glosses, independently generated from
        # the saved sentence. Never retranslate or publish raw NMT word alignment.
        if getattr(self._llm, "is_configured", True) is False:
            from services.provider_governor import ProviderBudgetExceeded
            raise ProviderBudgetExceeded("Configure a hint provider", code="provider_unavailable")
        if self._cache_repository and not self._cache_repository.check_daily_budget(owner_id, self._daily_token_limit):
            raise DailyBudgetExceededError("Daily token budget exceeded")
        token = llm_text_id.set(text_id)
        active = llm_check_active.set(ensure_lease)
        try:
            hints = asyncio.run(self._llm.generate_hints_async(source, translation, language, owner_id))
            from services.jev_hints import JevHintReviewer, MODEL as JEV_MODEL
            reviewed = isinstance(getattr(self._llm, "hint_reviewer", None), JevHintReviewer)
            metadata = {"mode": "partial" if any(not h.available for h in hints) else "aligned",
                "derivation_version": f"semantic-hints-v2:{JEV_MODEL}" if reviewed else "semantic-hints-v2",
                "review_reason": "hint_quality_unresolved" if any(h.review_kind == "hint" for h in hints) else
                                 "source_wording_unclear" if any(not h.available for h in hints) else None}
            hints = normalize_hints(source, hints, require_group_reasons=False)
            ensure_lease()
            if not self._repository.save_hints(text_id, owner_id, payload, source, translation, hints, metadata):
                raise RuntimeError("Sentence changed while hints were generated; retry hints for its saved translation")
        finally:
            llm_check_active.reset(active)
            llm_text_id.reset(token)

    def _fill_missing_definitions(
        self, record: TextRecord, words: list[TopWord],
        check_lease: Callable[[], None] = lambda: None,
    ) -> DictionaryOutcome:
        """Fetch missing definitions, separating absent entries from failed requests."""
        assert record.id is not None
        text_id = record.id
        definitions = self._repository.load_definitions(record.owner_id, record.language)
        for word in words:
            word.translation = definitions.get(word.word, word.translation)

        def fetch(word: TopWord) -> tuple[str, str]:
            check_lease()
            try:
                definition = self._dictionary.translate_word(word.word, record.language)
            except LeaseLostError:
                raise
            except Exception:
                logger.info("Dictionary lookup unavailable.")
                return word.word, "failed"
            if definition and definition.strip():
                check_lease()
                self._repository.fill_missing_word_definition(
                    text_id, record.owner_id, record.language, word.word, definition,
                )
                return word.word, "ready"
            return word.word, "missing"

        outcome = DictionaryOutcome()
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(copy_context().run, fetch, word) for word in words if not word.translation]
            for future in futures:
                word, state = future.result()
                if state == "failed":
                    outcome.failed.append(word)
                elif state == "missing":
                    outcome.missing.append(word)
        # A concurrent lookup may already have filled one of these entries.
        current = self._repository.load_definitions(record.owner_id, record.language)
        outcome.failed = [word for word in outcome.failed if not current.get(word)]
        outcome.missing = [word for word in outcome.missing if not current.get(word)]
        return outcome

    def _save_dictionary_outcome(self, record: TextRecord, outcome: DictionaryOutcome) -> None:
        assert record.id is not None
        self._repository.save_optional_work(record.id, record.owner_id, "dictionary", outcome.status, outcome.message)

    def rebuild_vocabulary(self, text_id: str, owner_id: str) -> TextData:
        """Re-extract all words locally without replacing sentences or exercises."""
        record = self._repository.load_one_text(int(text_id), owner_id)
        if record is None or record.id is None:
            raise IndexError("Text not found")
        source = self._practice_source(record) if record.source_text is not None else " ".join(
            sentence.original_text for sentence in self._repository.load_sentences(record.id, owner_id)
        )
        from services.vocabulary_service import canonical_language
        _, words = self._preprocessing.process_text(source, canonical_language(record.language))
        rows = [WordFrequencyRecord(owner_id=owner_id, text_id=record.id, **word) for word in words]
        self._repository.replace_vocabulary_only(record, rows)
        return self.get_one(text_id, owner_id)

    def repair_dictionary(self, text_id: str, owner_id: str) -> TextData:
        """Backfill the displayed vocabulary only; never enqueue AI enrichment."""
        tid = int(text_id)
        record = self._repository.load_one_text(tid, owner_id)
        if record is None:
            raise IndexError("Text not found")
        words = select_top_words(self._repository.load_word_frequencies(tid, owner_id),
                                 learned=self._repository.load_learned_words(owner_id, record.language))
        outcome = self._fill_missing_definitions(record, words)
        self._save_dictionary_outcome(record, outcome)
        return self.get_one(text_id, owner_id)

    def control_workflow(self, text_id: str, owner_id: str, payload):
        from repositories.workflow_repository import WorkflowRepository
        if self._repository.load_one_text(int(text_id), owner_id) is None:
            raise IndexError("Text not found")
        WorkflowRepository(self._repository._engine).control(int(text_id), owner_id, payload.action,
            payload.job_id, payload.acknowledge_possible_duplicate_billing)
        return self.get_one(text_id, owner_id)

    def retry_enrichment(self, text_id: str, owner_id: str) -> TextData:
        """Reset failed status/stage and re-enqueue background processing."""
        try:
            tid = int(text_id)
        except ValueError as error:
            raise ValueError(f"Invalid text ID format: {text_id}") from error

        record = self._repository.load_one_text(tid, owner_id)
        if record is None or record.id is None:
            raise IndexError("Text not found")

        if self.durable_workflow and not (record.intake_options or {}).get("durable_workflow"):
            from repositories.workflow_repository import WorkflowRepository
            WorkflowRepository(self._repository._engine).adopt(record.id, owner_id)
        elif (record.intake_options or {}).get("durable_workflow") and self._job_repository:
            from repositories.workflow_repository import WorkflowRepository
            work = WorkflowRepository(self._repository._engine)
            for job in self._job_repository.load_jobs_by_text(record.id, owner_id):
                if job.status in {"dead_letter", "retry_at"}:
                    work.control(record.id, owner_id, "retry", job.id)
        else:
            self._repository.queue_enrichment(record.id, owner_id)

        return self.get_one(text_id, owner_id)
