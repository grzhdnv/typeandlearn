"""Database-backed repository for text records."""

from typing import Any, Dict, List, Optional
import unicodedata
import hashlib
import json
from time import time
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from core.metadata import normalize_category, normalize_optional_metadata
from schemas.texts import AnnotationUpdateRequest

from models.analytics import PracticeSessionRecord
from models.jobs import BackgroundJobRecord, utc_now
from models.llm_logs import LlmLogRecord
from models.texts import (
    PracticeSentenceRecord,
    SentenceRecord,
    TextRecord,
    WordFrequencyRecord,
    LearnedWordRecord,
    DictionaryEntryRecord,
)
from schemas.texts import HintGroup
from core.work_context import write_session
from sqlalchemy import Engine, delete, func, or_, text, update
from sqlmodel import Session, col, select


class AnnotationConflictError(RuntimeError):
    """The source or annotations changed after the editor loaded them."""


class TextRepository:
    """Persist and retrieve text entries using a relational database with owner scoping."""

    def __init__(self, engine: Engine) -> None:
        """Initialize the repository with a SQLAlchemy database engine."""
        self._engine = engine

    def load_all_texts(self, owner_id: str) -> List[TextRecord]:
        """Load all stored text entries for an owner."""
        with Session(self._engine) as session:
            statement = (
                select(TextRecord)
                .where(TextRecord.owner_id == owner_id)
                .order_by(TextRecord.id)  # pyright: ignore
            )
            return list(session.exec(statement).all())

    def load_one_text(self, text_id: int, owner_id: str) -> Optional[TextRecord]:
        """Load a single text entry by database ID and owner ID."""
        with Session(self._engine) as session:
            statement = select(TextRecord).where(
                TextRecord.id == text_id,
                TextRecord.owner_id == owner_id,
            )
            return session.exec(statement).first()

    def load_sentences(self, text_id: int, owner_id: str) -> List[SentenceRecord]:
        """Load all sentences for a specific text and owner, properly ordered."""
        with Session(self._engine) as session:
            statement = (
                select(SentenceRecord)
                .where(
                    SentenceRecord.text_id == text_id,
                    SentenceRecord.owner_id == owner_id,
                )
                .order_by(col(SentenceRecord.paragraph_index), col(SentenceRecord.sentence_index))  # pyright: ignore
            )
            return list(session.exec(statement).all())

    def load_practice_sentences(self, text_id: int, owner_id: str) -> List[PracticeSentenceRecord]:
        """Load all practice sentences for a specific text and owner."""
        with Session(self._engine) as session:
            statement = (
                select(PracticeSentenceRecord)
                .where(
                    PracticeSentenceRecord.text_id == text_id,
                    PracticeSentenceRecord.owner_id == owner_id,
                )
                .order_by(col(PracticeSentenceRecord.sentence_index))  # pyright: ignore
            )
            return list(session.exec(statement).all())

    def load_word_frequencies(self, text_id: int, owner_id: str) -> List[WordFrequencyRecord]:
        """Load word frequencies for a specific text and owner, sorted by highest count."""
        with Session(self._engine) as session:
            statement = (
                select(WordFrequencyRecord)
                .where(
                    WordFrequencyRecord.text_id == text_id,
                    WordFrequencyRecord.owner_id == owner_id,
                )
                .order_by(WordFrequencyRecord.count.desc(), WordFrequencyRecord.word, WordFrequencyRecord.id)  # pyright: ignore
            )
            return list(session.exec(statement).all())

    def load_definitions(self, owner_id: str, language: str) -> dict[str, str]:
        """Read saved definitions even when their original source no longer exists."""
        with Session(self._engine) as session:
            rows = session.exec(select(DictionaryEntryRecord).where(
                DictionaryEntryRecord.owner_id == owner_id,
                DictionaryEntryRecord.language == language.strip().lower(),
            )).all()
            return {row.word: row.definition for row in rows}

    def _retain_definition(self, session: Session, owner_id: str, language: str,
                           word: str, definition: str) -> None:
        """First saved definition wins; preserve differing legacy definitions too."""
        if not definition.strip():
            return
        language, word = language.strip().lower(), unicodedata.normalize("NFC", word)
        insert = postgres_insert if self._engine.dialect.name == "postgresql" else sqlite_insert
        session.execute(insert(DictionaryEntryRecord).values(
            owner_id=owner_id, language=language, word=word, definition=definition,
            alternate_definitions=[],
        ).on_conflict_do_nothing(index_elements=["owner_id", "language", "word"]))
        entry = session.exec(select(DictionaryEntryRecord).where(
            DictionaryEntryRecord.owner_id == owner_id,
            DictionaryEntryRecord.language == language, DictionaryEntryRecord.word == word,
        ).with_for_update()).one()
        if definition != entry.definition and definition not in entry.alternate_definitions:
            entry.alternate_definitions = [*entry.alternate_definitions, definition]
            session.add(entry)

    def load_learned_words(self, owner_id: str, language: str) -> set[str]:
        with Session(self._engine) as session:
            words = session.exec(select(LearnedWordRecord.word).where(
                LearnedWordRecord.owner_id == owner_id,
                LearnedWordRecord.language == language.strip().lower(),
            )).all()
            return {unicodedata.normalize("NFC", word) for word in words}

    def set_word_learned(self, owner_id: str, language: str, word: str, learned: bool) -> None:
        language, word = language.strip().lower(), unicodedata.normalize("NFC", word)
        with write_session(self._engine) as session:
            if learned:
                insert = postgres_insert if self._engine.dialect.name == "postgresql" else sqlite_insert
                session.execute(insert(LearnedWordRecord).values(
                    owner_id=owner_id, language=language, word=word, learned_at=time(),
                ).on_conflict_do_nothing(index_elements=["owner_id", "language", "word"]))
            else:
                session.exec(delete(LearnedWordRecord).where(
                    col(LearnedWordRecord.owner_id) == owner_id,
                    col(LearnedWordRecord.language) == language,
                    col(LearnedWordRecord.word) == word,
                ))
            session.commit()

    def replace_vocabulary_only(self, expected: TextRecord, frequencies: list[WordFrequencyRecord]) -> None:
        """Refresh local extraction atomically, retaining all other saved content."""
        from services.word_selection import rank_words
        with write_session(self._engine) as session:
            current = session.exec(select(TextRecord).where(
                TextRecord.id == expected.id, TextRecord.owner_id == expected.owner_id,
            ).with_for_update()).first()
            if current is None:
                raise IndexError("Text not found")
            if (current.language != expected.language or current.source_text != expected.source_text
                    or (current.intake_options or {}).get("practice_body_start") != (expected.intake_options or {}).get("practice_body_start")):
                raise AnnotationConflictError("Text changed during vocabulary refresh. Try again.")
            active = session.exec(select(BackgroundJobRecord.id).where(
                BackgroundJobRecord.text_id == expected.id,
                BackgroundJobRecord.owner_id == expected.owner_id,
                BackgroundJobRecord.task_type == "process_text",
                col(BackgroundJobRecord.status).in_(["pending", "leased"]),
            )).first()
            if active is not None:
                raise AnnotationConflictError("Wait for text preparation to finish before refreshing vocabulary.")
            if any(row.text_id != expected.id or row.owner_id != expected.owner_id for row in frequencies):
                raise ValueError("Vocabulary must belong to this text and owner")
            existing = list(session.exec(select(WordFrequencyRecord).where(
                WordFrequencyRecord.text_id == expected.id,
                WordFrequencyRecord.owner_id == expected.owner_id,
            )).all())
            definitions = {word.word: word.translation for word in rank_words(existing) if word.translation}
            for row in frequencies:
                row.translation = definitions.get(unicodedata.normalize("NFC", row.word))
            session.exec(delete(WordFrequencyRecord).where(
                col(WordFrequencyRecord.text_id) == expected.id,
                col(WordFrequencyRecord.owner_id) == expected.owner_id,
            ))
            session.add_all(frequencies)
            session.commit()

    def load_vocabulary_texts(self, owner_id: str) -> list[tuple[int, str, str]]:
        """Read account text selectors without loading sources or annotations."""
        with Session(self._engine) as session:
            rows = session.exec(select(TextRecord.id, TextRecord.title, TextRecord.language)
                                .where(TextRecord.owner_id == owner_id)).all()
            return [(tid, title, language) for tid, title, language in rows if tid is not None]

    def load_vocabulary_rows(self, owner_id: str, language: str) -> list[WordFrequencyRecord]:
        """Load every saved vocabulary row in one owner's selected language."""
        with Session(self._engine) as session:
            rows = session.exec(select(WordFrequencyRecord)
                .join(TextRecord, (col(WordFrequencyRecord.text_id) == col(TextRecord.id))
                      & (col(WordFrequencyRecord.owner_id) == col(TextRecord.owner_id)))
                .where(WordFrequencyRecord.owner_id == owner_id,
                       TextRecord.owner_id == owner_id,
                       func.lower(func.trim(TextRecord.language)) == language.strip().lower()))
            return list(rows.all())

    def load_language_word_counts(
        self, owner_id: str, language: str, words: list[str]
    ) -> dict[str, int]:
        """Aggregate selected saved word forms within one owner's language library.

        A single grouped query includes all vocabulary rows, not just each text's
        displayed top 15. Preserve lexical case and ß/ss distinctions; accept NFC
        and decomposed spellings of the same form without a data rewrite.
        """
        variants = {form for word in words for form in (
            unicodedata.normalize("NFC", word), unicodedata.normalize("NFD", word)
        )}
        if not variants:
            return {}
        with Session(self._engine) as session:
            rows = session.exec(
                select(WordFrequencyRecord.word, func.sum(WordFrequencyRecord.count))
                .join(TextRecord, (col(WordFrequencyRecord.text_id) == col(TextRecord.id))
                      & (col(WordFrequencyRecord.owner_id) == col(TextRecord.owner_id)))
                .where(
                    WordFrequencyRecord.owner_id == owner_id,
                    TextRecord.owner_id == owner_id,
                    func.lower(func.trim(TextRecord.language)) == language.strip().lower(),
                    col(WordFrequencyRecord.word).in_(variants),
                )
                .group_by(WordFrequencyRecord.word)
            ).all()
        totals: dict[str, int] = {}
        for word, count in rows:
            key = unicodedata.normalize("NFC", word)
            totals[key] = totals.get(key, 0) + int(count)
        return totals

    def load_titles(self, owner_id: str) -> List[TextRecord]:
        """Load metadata for all texts of an owner for lightweight lists."""
        with Session(self._engine) as session:
            statement = (
                select(TextRecord)
                .where(TextRecord.owner_id == owner_id)
                .order_by(TextRecord.id)  # pyright: ignore
            )
            return list(session.exec(statement).all())

    def save_text(self, record: TextRecord) -> TextRecord:
        """Write a new or updated text record to the database."""
        with write_session(self._engine) as session:
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def save_text_with_job(
        self,
        record: TextRecord,
        task_type: str,
        payload: Dict[str, Any],
        sentences: List[SentenceRecord],
        frequencies: List[WordFrequencyRecord],
    ) -> tuple[TextRecord, BackgroundJobRecord]:
        """Atomically persist a text record, its initial sentences, frequencies, and a background job in a single transaction."""
        with write_session(self._engine) as session:
            if record.submission_id:
                if self._engine.dialect.name == "postgresql":
                    key = int.from_bytes(hashlib.sha256(
                        f"{record.owner_id}:{record.submission_id}".encode()).digest()[:8], signed=True)
                    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
                existing = session.exec(select(TextRecord).where(
                    TextRecord.owner_id == record.owner_id,
                    TextRecord.submission_id == record.submission_id)).first()
                if existing:
                    if existing.submission_hash != record.submission_hash:
                        raise ValueError("This submission ID was already used for a different draft")
                    job = session.exec(select(BackgroundJobRecord).where(
                        BackgroundJobRecord.text_id == existing.id,
                        BackgroundJobRecord.owner_id == existing.owner_id,
                        BackgroundJobRecord.task_type == task_type)).first()
                    if job is None:
                        raise ValueError("Saved submission has no processing job")
                    return existing, job
            session.add(record)
            session.flush()
            assert record.id is not None

            for s in sentences:
                s.text_id = record.id
                session.add(s)

            for f in frequencies:
                f.text_id = record.id
                session.add(f)

            job = BackgroundJobRecord(
                owner_id=record.owner_id,
                text_id=record.id,
                task_type=task_type,
                payload=payload,
                status="pending",
                attempt_count=0,
                max_retries=3,
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            session.add(job)
            session.commit()
            session.refresh(record)
            session.refresh(job)
            return record, job

    def queue_enrichment(
        self,
        text_id: int,
        owner_id: str,
        *,
        frequencies: Optional[List[WordFrequencyRecord]] = None,
        filtering_method: Optional[str] = None,
    ) -> None:
        """Commit a text reset and its queue entry together; never duplicate live work."""
        with write_session(self._engine, text_id) as session:
            if self._engine.dialect.name == "postgresql":
                session.execute(
                    text("SELECT pg_advisory_xact_lock(:text_id)"), {"text_id": text_id}
                )
            record = session.exec(
                select(TextRecord)
                .where(
                    TextRecord.id == text_id,
                    TextRecord.owner_id == owner_id,
                )
                .with_for_update()
            ).first()
            if record is None:
                raise IndexError("Text not found")
            jobs = session.exec(
                select(BackgroundJobRecord)
                .where(
                    BackgroundJobRecord.owner_id == owner_id,
                    BackgroundJobRecord.text_id == text_id,
                    col(BackgroundJobRecord.task_type).in_(["process_text", "prepare_text"]),
                    BackgroundJobRecord.status.in_(["pending", "leased"]),  # pyright: ignore
                )
                .with_for_update()
            ).all()
            if any(job.status == "leased" for job in jobs):
                raise ValueError("Enrichment is already running; wait for it to finish")
            if filtering_method is not None and (record.intake_options or {}).get("durable_workflow"):
                active = session.exec(select(BackgroundJobRecord.id).where(
                    BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id,
                    BackgroundJobRecord.status == "leased")).first()
                if active is not None:
                    raise ValueError("Wait for active processing before changing exercise targets")
                session.exec(update(BackgroundJobRecord).where(
                    col(BackgroundJobRecord.text_id) == text_id, col(BackgroundJobRecord.owner_id) == owner_id,
                    col(BackgroundJobRecord.status) != "completed").values(status="superseded", worker_id=None, leased_until=None))
            if frequencies is not None:
                session.exec(
                    delete(WordFrequencyRecord).where(
                        col(WordFrequencyRecord.owner_id) == owner_id,
                        col(WordFrequencyRecord.text_id) == text_id,
                    )
                )
                session.add_all(frequencies)
            if filtering_method is not None:
                options: Dict[str, Any] = dict(
                    record.intake_options or {"prepared": True, "metadata_done": True}
                )
                options.pop("exercise_checkpoint", None)
                options.update(
                    filtering_method=filtering_method,
                    words_pending=True,
                    workflow_revision=__import__("uuid").uuid4().hex,
                    regenerate_practice=True,
                    strict_filtering=filtering_method == "llm",
                )
                record.intake_options = options
            record.status = "processing"
            record.enrichment_stage = "queued"
            record.error_message = None
            session.add(record)
            if filtering_method is not None and (record.intake_options or {}).get("durable_workflow"):
                jobs = []
            if jobs:
                # A manual retry can wake the existing backoff, but keeps its budget.
                for job in jobs:
                    job.leased_until = None
                    session.add(job)
            else:
                session.add(
                    BackgroundJobRecord(
                        owner_id=owner_id,
                        text_id=text_id,
                        task_type="prepare_text" if (record.intake_options or {}).get("durable_workflow") else "process_text",
                        payload={"text_id": text_id},
                    )
                )
            session.commit()

    def update_progress(
        self, text_id: int, owner_id: str, sentence_index: Optional[int] = None
    ) -> TextRecord:
        """Update only progress, without overwriting concurrent preparation or metadata."""
        with write_session(self._engine, text_id) as session:
            record = session.exec(
                select(TextRecord)
                .where(
                    TextRecord.id == text_id,
                    TextRecord.owner_id == owner_id,
                )
                .with_for_update()
            ).first()
            if record is None:
                raise IndexError("Text not found")
            indices = set(record.completed_sentence_indices or [])
            if sentence_index is None:
                indices.clear()
            elif sentence_index < 0 or sentence_index >= record.total_sentences:
                raise ValueError("Sentence index is outside the original text")
            else:
                indices.add(sentence_index)
            record.completed_sentence_indices = sorted(indices)
            record.completed_sentences = len(indices)
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def update_processing_state(
        self,
        text_id: int,
        owner_id: str,
        status: str,
        stage: str,
        error: Optional[str] = None,
    ) -> TextRecord:
        with write_session(self._engine, text_id) as session:
            record = session.exec(
                select(TextRecord)
                .where(
                    TextRecord.id == text_id,
                    TextRecord.owner_id == owner_id,
                )
                .with_for_update()
            ).one()
            record.status, record.enrichment_stage, record.error_message = (
                status,
                stage,
                error,
            )
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def save_optional_work(self, text_id: int, owner_id: str, kind: str,
                           status: str, error: str | None = None) -> None:
        with write_session(self._engine, text_id) as session:
            record = session.exec(select(TextRecord).where(TextRecord.id == text_id,
                TextRecord.owner_id == owner_id).with_for_update()).one()
            record.optional_work = {**(record.optional_work or {}), kind: {"status": status, "error": error}}
            session.add(record)
            session.commit()

    def apply_metadata(
        self, text_id: int, owner_id: str, values: Dict[str, Any], *, inferred: bool = False,
        practice_body_start: int | None = None,
    ) -> TextRecord:
        with write_session(self._engine, text_id) as session:
            if self._engine.dialect.name == "postgresql":
                session.execute(text("SELECT pg_advisory_xact_lock(:text_id)"), {"text_id": text_id})
            record = session.exec(
                select(TextRecord)
                .where(
                    TextRecord.id == text_id,
                    TextRecord.owner_id == owner_id,
                )
                .with_for_update()
            ).one()
            defaults = {
                "title": "[Untitled]",
                "language": "Unknown",
                "difficulty_level": "Unrated",
                "author": None,
                "category": None,
            }
            options = dict(record.intake_options or {})
            changing_language = not inferred and "language" in values and values["language"] != record.language
            prepared = options.get("prepared") or bool(session.exec(select(SentenceRecord.id).where(
                SentenceRecord.text_id == text_id, SentenceRecord.owner_id == owner_id)).first())
            if changing_language:
                active = session.exec(select(BackgroundJobRecord.id).where(
                    BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id,
                    BackgroundJobRecord.status == "leased")).first()
                if active is not None:
                    raise ValueError("Wait for enrichment to finish before changing the language")
            if changing_language and prepared:
                if not values.get("reprocess_language"):
                    raise ValueError("Changing language requires confirmation to rebuild translations, vocabulary and exercises and reset typing progress")
                if record.source_text is None:
                    rows = self._hint_rows(session, text_id, owner_id, "original")
                    paragraphs: dict[int, list[str]] = {}
                    for row in rows:
                        assert isinstance(row, SentenceRecord)
                        paragraphs.setdefault(row.paragraph_index, []).append(row.original_text)
                    record.source_text = "\n\n".join(" ".join(lines) for lines in paragraphs.values())
                for model in (SentenceRecord, PracticeSentenceRecord, WordFrequencyRecord):
                    session.exec(delete(model).where(col(model.text_id) == text_id, col(model.owner_id) == owner_id))
                session.exec(delete(BackgroundJobRecord).where(
                    col(BackgroundJobRecord.text_id) == text_id, col(BackgroundJobRecord.owner_id) == owner_id))
                options.update(prepared=False, words_pending=True, metadata_done=True, regenerate_practice=False, workflow_revision=__import__("uuid").uuid4().hex)
                options.pop("exercise_checkpoint", None)
                record.completed_sentences = 0
                record.completed_sentence_indices = []
                record.total_sentences = 0
                record.word_count = 0
                record.optional_work = None
                record.status, record.enrichment_stage, record.error_message = "processing", "queued", None
                session.add(BackgroundJobRecord(owner_id=owner_id, text_id=text_id, task_type="prepare_text" if options.get("durable_workflow") else "process_text", payload={}))
            missing = options.get("missing_metadata", [])
            for name in defaults:
                if name not in values:
                    continue
                value = values[name]
                current = getattr(record, name)
                if name in {"author", "category"}:
                    normalize = normalize_category if name == "category" else normalize_optional_metadata
                    value = normalize(value)
                    current = normalize(current)
                elif value is None:
                    continue
                if not inferred or (name in missing and current == defaults[name]):
                    setattr(record, name, value)
            if practice_body_start is not None and not options.get("prepared") and not options.get("headers_checked"):
                if not 0 <= practice_body_start < len(record.source_text or ""):
                    raise ValueError("Invalid practice source boundary")
                options.update(practice_body_start=practice_body_start, headers_checked=True)
            if inferred:
                options["metadata_done"] = True
                record.intake_options = options
            else:
                # Even explicit edits matching a placeholder must beat inference.
                options["missing_metadata"] = [
                    name for name in missing if name not in values
                ]
                if record.intake_options is not None or (changing_language and prepared):
                    record.intake_options = options
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def save_preparation(
        self,
        text_id: int,
        owner_id: str,
        language: str,
        frequencies: List[WordFrequencyRecord],
        *,
        sentences: Optional[List[SentenceRecord]] = None,
        words_pending: bool = False,
        practice_body_start: int | None = None,
    ) -> TextRecord:
        """Commit sentence boundaries and vocabulary checkpoints without replacing progress."""
        with write_session(self._engine, text_id) as session:
            record = session.exec(
                select(TextRecord)
                .where(
                    TextRecord.id == text_id,
                    TextRecord.owner_id == owner_id,
                )
                .with_for_update()
            ).one()
            if record.language != language:
                raise ValueError("Language changed during preparation; retry enrichment")
            options = dict(record.intake_options or {})
            if sentences is not None:
                if options.get("prepared"):
                    return record
                if practice_body_start is not None:
                    if not 0 <= practice_body_start < len(record.source_text or ""):
                        raise ValueError("Invalid practice source boundary")
                    options.update(practice_body_start=practice_body_start, headers_checked=True)
                session.add_all(sentences)
                record.total_sentences = len(sentences)
                record.word_count = sum(
                    len(sentence.original_text.split()) for sentence in sentences
                )
                record.estimated_time_minutes = max(1, record.word_count // 40)
                options["prepared"] = True
            session.exec(
                delete(WordFrequencyRecord).where(
                    col(WordFrequencyRecord.owner_id) == owner_id,
                    col(WordFrequencyRecord.text_id) == text_id,
                )
            )
            session.add_all(frequencies)
            options["words_pending"] = words_pending
            record.intake_options = options
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def update_text(self, record: TextRecord) -> TextRecord:
        """Update an existing text record in the database."""
        with write_session(self._engine) as session:
            merged_record = session.merge(record)
            session.commit()
            session.refresh(merged_record)
            return merged_record

    def _hint_rows(self, session: Session, text_id: int, owner_id: str, target_type: str):
        model = SentenceRecord if target_type == "original" else PracticeSentenceRecord
        order = [col(SentenceRecord.paragraph_index), col(SentenceRecord.sentence_index)] if target_type == "original" else [col(PracticeSentenceRecord.sentence_index)]
        return list(session.exec(select(model).where(model.text_id == text_id, model.owner_id == owner_id).order_by(*order)).all())

    def queue_hints(self, text_id: int, owner_id: str, *, target_type: str | None = None,
                    sentence_index: int | None = None, retry: bool = False) -> None:
        """Serialize deduplication/promotions with edits and concurrent page requests."""
        with write_session(self._engine, text_id) as session:
            parent = session.exec(select(TextRecord).where(TextRecord.id == text_id, TextRecord.owner_id == owner_id).with_for_update()).first()
            if parent is None:
                raise IndexError("Text not found")
            jobs = list(session.exec(select(BackgroundJobRecord).where(
                BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id,
                col(BackgroundJobRecord.task_type).in_(["practice_hints", "background_hints"])
            ).order_by(col(BackgroundJobRecord.id))).all())
            for kind in ([target_type] if target_type else ["original", "generated"]):
                rows = self._hint_rows(session, text_id, owner_id, kind)
                if sentence_index is not None:
                    if sentence_index >= len(rows):
                        raise IndexError("Sentence not found")
                    rows = rows[sentence_index:sentence_index + 3]
                for row in rows:
                    rebuilding = retry and self._rebuildable_hints(row)
                    if not (row.translation or "").strip() or (row.translation_hints and not rebuilding):
                        continue
                    existing = [job for job in jobs if job.payload.get("target_type") == kind and job.payload.get("sentence_id") == row.id and (not (parent.intake_options or {}).get("durable_workflow") or job.payload.get("revision") == (parent.intake_options or {}).get("workflow_revision"))]
                    job = existing[-1] if existing else None
                    if job and job.status in {"pending", "leased"}:
                        if target_type and job.status == "pending":
                            job.task_type = "practice_hints"
                            if rebuilding:
                                job.payload = {**job.payload, "rebuild": True,
                                    "expected_hints": row.translation_hints, "expected_metadata": row.alignment_metadata,
                                    "expected_translation": row.translation,
                                    "expected_source": row.original_text if isinstance(row, SentenceRecord) else row.sentence,
                                    "expected_language": parent.language}
                            session.add(job)
                        continue
                    if job and not retry:
                        continue
                    session.add(BackgroundJobRecord(owner_id=owner_id, text_id=text_id,
                        task_type="practice_hints" if target_type else "background_hints",
                        status="paused" if (parent.intake_options or {}).get("workflow_paused") else "pending",
                        payload={"target_type": kind, "sentence_id": row.id,
                            **({"revision": (parent.intake_options or {}).get("workflow_revision")} if (parent.intake_options or {}).get("durable_workflow") else {}),
                            **({"rebuild": True, "expected_hints": row.translation_hints,
                                "expected_metadata": row.alignment_metadata, "expected_translation": row.translation,
                                "expected_source": row.original_text if isinstance(row, SentenceRecord) else row.sentence,
                                "expected_language": parent.language} if rebuilding else {})}, max_retries=1))
            session.commit()

    def hint_statuses(self, text_id: int, owner_id: str) -> dict:
        with Session(self._engine) as session:
            jobs = session.exec(select(BackgroundJobRecord).where(
                BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id,
                col(BackgroundJobRecord.task_type).in_(["practice_hints", "background_hints"])
            ).order_by(col(BackgroundJobRecord.id))).all()
            statuses = {"pending": "queued", "leased": "generating", "dead_letter": "failed", "completed": "missing"}
            return {(j.payload.get("target_type"), j.payload.get("sentence_id")): statuses.get(j.status, "missing") for j in jobs}

    @staticmethod
    def _rebuildable_hints(row) -> bool:
        metadata = row.alignment_metadata or {}
        if metadata.get("review_reason") == "manual_edit" or metadata.get("mode") == "manual":
            return False
        return metadata.get("derivation_version") == "semantic-hints-v1" or metadata.get("derivation_version", "").startswith("de-alignment-") or metadata.get("mode") in {"partial", "unavailable"} or (metadata.get("mode") == "aligned"
            and any(h.get("available", True) and not h.get("alignment") for h in row.translation_hints or []))

    @classmethod
    def _matches_hint_rebuild(cls, row, parent, payload: dict) -> bool:
        return bool(payload.get("rebuild") and cls._rebuildable_hints(row)
            and row.translation_hints == payload.get("expected_hints")
            and row.alignment_metadata == payload.get("expected_metadata")
            and row.translation == payload.get("expected_translation")
            and (row.original_text if isinstance(row, SentenceRecord) else row.sentence) == payload.get("expected_source")
            and parent.language == payload.get("expected_language"))

    def hint_snapshot(self, text_id: int, owner_id: str, payload: dict):
        with Session(self._engine) as session:
            parent = session.exec(select(TextRecord).where(TextRecord.id == text_id, TextRecord.owner_id == owner_id)).first()
            if parent is None:
                return None
            model = SentenceRecord if payload.get("target_type") == "original" else PracticeSentenceRecord
            row = session.exec(select(model).where(model.id == payload.get("sentence_id"), model.text_id == text_id, model.owner_id == owner_id)).first()
            if row is None or not (row.translation or "").strip():
                return None
            if payload.get("rebuild"):
                if not self._matches_hint_rebuild(row, parent, payload):
                    return None
            elif row.translation_hints:
                return None
            return (row.original_text if isinstance(row, SentenceRecord) else row.sentence, row.translation or "", parent.language)

    def save_hints(self, text_id: int, owner_id: str, payload: dict, source: str,
                   translation: str, hints: list[HintGroup], alignment_metadata: dict | None = None) -> bool:
        """Lock and compare before changing only hints, preserving concurrent edits."""
        model = SentenceRecord if payload.get("target_type") == "original" else PracticeSentenceRecord
        with write_session(self._engine, text_id) as session:
            parent = session.exec(select(TextRecord).where(TextRecord.id == text_id,
                TextRecord.owner_id == owner_id).with_for_update()).first()
            if parent is None:
                return False
            row = session.exec(select(model).where(model.id == payload.get("sentence_id"),
                model.text_id == text_id, model.owner_id == owner_id).with_for_update()).first()
            if row is None or row.translation != translation:
                return False
            if payload.get("rebuild"):
                if not self._matches_hint_rebuild(row, parent, payload):
                    return False
            elif row.translation_hints:
                return False
            current_source = row.original_text if isinstance(row, SentenceRecord) else row.sentence
            if current_source != source:
                return False
            row.translation_hints = [h.model_dump() for h in hints]
            # Retain raw translation evidence separately from semantic hint provenance.
            row.alignment_metadata = ({**(row.alignment_metadata or {}), **alignment_metadata}
                if alignment_metadata and alignment_metadata.get("derivation_version", "").startswith("semantic-hints-")
                else alignment_metadata)
            session.add(row)
            session.commit()
            return True

    def update_sentence(self, record: SentenceRecord) -> SentenceRecord:
        """Update an existing sentence record in the database."""
        with write_session(self._engine) as session:
            merged_record = session.merge(record)
            session.commit()
            session.refresh(merged_record)
            return merged_record

    def update_annotations(self, text_id: int, owner_id: str, payload: AnnotationUpdateRequest) -> None:
        """Lock against retry/regeneration; compare before changing only annotation text."""
        with write_session(self._engine, text_id) as session:
            if self._engine.dialect.name == "postgresql":
                session.execute(text("SELECT pg_advisory_xact_lock(:text_id)"), {"text_id": text_id})
            parent = session.exec(select(TextRecord).where(
                TextRecord.id == text_id, TextRecord.owner_id == owner_id
            ).with_for_update()).first()
            if parent is None:
                raise IndexError("Text not found")
            active = session.exec(select(BackgroundJobRecord).where(
                BackgroundJobRecord.text_id == text_id, BackgroundJobRecord.owner_id == owner_id,
                col(BackgroundJobRecord.status).in_(["pending", "leased"] if (parent.intake_options or {}).get("regenerate_practice") else ["leased"])
            )).first()
            if parent.status in {"pending", "processing"} or active:
                raise AnnotationConflictError("Wait for enrichment to finish before editing")
            if payload.target_type == "original":
                records = list(session.exec(select(SentenceRecord).where(
                    SentenceRecord.text_id == text_id, SentenceRecord.owner_id == owner_id
                ).order_by(col(SentenceRecord.paragraph_index), col(SentenceRecord.sentence_index))).all())
            else:
                records = list(session.exec(select(PracticeSentenceRecord).where(
                    PracticeSentenceRecord.text_id == text_id, PracticeSentenceRecord.owner_id == owner_id
                ).order_by(col(PracticeSentenceRecord.sentence_index))).all())
            if payload.sentence_index >= len(records):
                raise IndexError("Sentence not found")
            record = records[payload.sentence_index]
            source = record.original_text if isinstance(record, SentenceRecord) else record.sentence
            hints = record.translation_hints or []
            if isinstance(hints, dict):
                hints = [{"words": [k], "hint": v} for k, v in hints.items()]
            if source != payload.source or (record.translation or "") != payload.expected_translation or [h["hint"] for h in hints] != payload.expected_hints:
                raise AnnotationConflictError("Annotations changed; reload this sentence before saving")
            if len(hints) != len(payload.hints):
                raise ValueError("Edit existing hint text without changing the groups")
            translation_changed = record.translation != payload.translation
            record.translation = payload.translation
            edited_hints = []
            for hint, hint_text in zip(hints, payload.hints, strict=True):
                if hint_text is None:
                    if hint.get("available", True):
                        raise ValueError("Existing hints cannot be cleared")
                    edited_hints.append(hint)
                else:
                    edited = {**hint, "hint": hint_text}
                    edited.pop("available", None)
                    if hint_text != hint.get("hint") or translation_changed:
                        edited.pop("alignment", None)
                        edited.pop("grammar_note", None)
                    edited_hints.append(edited)
            record.translation_hints = edited_hints
            record.alignment_metadata = {"mode": "manual", "derivation_version": "manual-v1",
                                         "review_reason": "manual_edit"}
            if isinstance(record, SentenceRecord):
                record.status = "processed"
            session.add(record)
            session.commit()

    def save_exercise_checkpoint(self, text_id: int, owner_id: str, language: str, state: dict) -> None:
        """Persist unpublished drafts/results without replacing existing usable exercises."""
        with write_session(self._engine, text_id) as session:
            parent = session.exec(select(TextRecord).where(TextRecord.id == text_id,
                TextRecord.owner_id == owner_id).with_for_update()).first()
            if parent is None or parent.language != language:
                raise AnnotationConflictError("Text changed while saving exercise drafts")
            parent.intake_options = {**(parent.intake_options or {}), "exercise_checkpoint": json.loads(json.dumps(state))}
            session.add(parent)
            session.commit()

    def replace_practice_sentences(self, text_id: int, owner_id: str, sentences: List[PracticeSentenceRecord]) -> None:
        """Publish a complete new set atomically and clear its regeneration request."""
        with write_session(self._engine, text_id) as session:
            parent = session.exec(select(TextRecord).where(
                TextRecord.id == text_id, TextRecord.owner_id == owner_id
            ).with_for_update()).one()
            if any(s.text_id != text_id or s.owner_id != owner_id for s in sentences):
                raise ValueError("Practice sentences must belong to this text and owner")
            session.exec(delete(PracticeSentenceRecord).where(
                col(PracticeSentenceRecord.text_id) == text_id, col(PracticeSentenceRecord.owner_id) == owner_id
            ))
            session.add_all(sentences)
            options = {**(parent.intake_options or {}), "regenerate_practice": False}
            options.pop("exercise_checkpoint", None)
            parent.intake_options = options
            session.add(parent)
            session.commit()

    def fill_missing_word_definition(
        self, text_id: int, owner_id: str, language: str, word: str, definition: str,
    ) -> None:
        """Update only blank definitions on current rows, preserving concurrent edits.

        Lock the parent like vocabulary regeneration; stale language results and
        deleted texts cannot recreate rows or overwrite learning content.
        """
        with write_session(self._engine, text_id) as session:
            parent = session.exec(select(TextRecord).where(
                TextRecord.id == text_id, TextRecord.owner_id == owner_id,
            ).with_for_update()).first()
            if parent is None or parent.language.strip().lower() != language.strip().lower():
                return
            rows = session.exec(select(WordFrequencyRecord).where(
                WordFrequencyRecord.text_id == text_id,
                WordFrequencyRecord.owner_id == owner_id,
            )).all()
            word = unicodedata.normalize("NFC", word)
            if not any(unicodedata.normalize("NFC", row.word) == word for row in rows):
                return
            # Save independently, but only while the requesting source is valid.
            # Legacy row copies remain for compatibility with older exports.
            existing = next((row.translation for row in rows
                             if unicodedata.normalize("NFC", row.word) == word
                             and (row.translation or "").strip()), None)
            if existing:
                self._retain_definition(session, owner_id, language, word, existing)
            if definition.strip():
                self._retain_definition(session, owner_id, language, word, definition)
            for row in rows:
                if (unicodedata.normalize("NFC", row.word) == word
                        and not (row.translation or "").strip()):
                    session.execute(update(WordFrequencyRecord).where(
                        col(WordFrequencyRecord.id) == row.id,
                        col(WordFrequencyRecord.owner_id) == owner_id,
                        col(WordFrequencyRecord.text_id) == text_id,
                        col(WordFrequencyRecord.word) == row.word,
                        or_(col(WordFrequencyRecord.translation).is_(None),
                            func.trim(WordFrequencyRecord.translation) == ""),
                        select(TextRecord.id).where(
                            TextRecord.id == text_id, TextRecord.owner_id == owner_id,
                            func.lower(func.trim(TextRecord.language)) == language.strip().lower(),
                        ).exists(),
                    ).values(translation=definition))
            session.commit()

    def update_word_frequency(self, record: WordFrequencyRecord) -> WordFrequencyRecord:
        """Update an existing word frequency record in the database."""
        with write_session(self._engine) as session:
            merged_record = session.merge(record)
            session.commit()
            session.refresh(merged_record)
            return merged_record

    def save_sentences(self, sentences: List[SentenceRecord]) -> None:
        """Bulk save sentences to the database."""
        with write_session(self._engine) as session:
            session.add_all(sentences)
            session.commit()

    def save_practice_sentences(self, sentences: List[PracticeSentenceRecord]) -> None:
        """Bulk save practice sentences to the database."""
        with write_session(self._engine) as session:
            session.add_all(sentences)
            session.commit()

    def save_word_frequencies(self, frequencies: List[WordFrequencyRecord]) -> None:
        """Bulk save word frequencies to the database."""
        with write_session(self._engine) as session:
            session.add_all(frequencies)
            session.flush()
            for row in frequencies:
                if row.translation:
                    parent = session.get(TextRecord, row.text_id)
                    if parent is not None and parent.owner_id == row.owner_id:
                        self._retain_definition(session, row.owner_id, parent.language, row.word, row.translation)
            session.commit()

    def delete_word_frequencies(self, text_id: int, owner_id: str) -> None:
        """Delete all word frequencies for a specific text and owner."""
        with write_session(self._engine, text_id) as session:
            statement = select(WordFrequencyRecord).where(
                WordFrequencyRecord.text_id == text_id,
                WordFrequencyRecord.owner_id == owner_id,
            )  # pyright: ignore
            records = session.exec(statement).all()
            for record in records:
                session.delete(record)
            session.commit()

    def delete_practice_sentences(self, text_id: int, owner_id: str) -> None:
        """Delete all practice sentences for a specific text and owner."""
        with write_session(self._engine, text_id) as session:
            statement = select(PracticeSentenceRecord).where(
                PracticeSentenceRecord.text_id == text_id,
                PracticeSentenceRecord.owner_id == owner_id,
            )  # pyright: ignore
            records = session.exec(statement).all()
            for record in records:
                session.delete(record)
            session.commit()

    def delete_text(self, text_id: int, owner_id: str) -> Optional[TextRecord]:
        """Delete one text entry and its dependent records by ID and owner ID."""
        with write_session(self._engine, text_id) as session:
            record = self.load_one_text(text_id, owner_id)
            if record is not None:
                for table in (
                    LlmLogRecord,
                    SentenceRecord,
                    PracticeSentenceRecord,
                    WordFrequencyRecord,
                    PracticeSessionRecord,
                    BackgroundJobRecord,
                ):
                    session.exec(delete(table).where(col(table.text_id) == text_id, col(table.owner_id) == owner_id))
                session.delete(record)
                session.commit()
            return record
