"""Database models for structured text records."""

from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, Column, Index
from sqlmodel import Field, SQLModel


class TextRecord(SQLModel, table=True):
    """Database record representation of a text unit."""

    __tablename__ = "texts"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (Index("ix_texts_owner_id_id", "owner_id", "id"),
                      Index("ix_texts_owner_submission", "owner_id", "submission_id", unique=True))

    submission_id: Optional[str] = Field(default=None)
    submission_hash: Optional[str] = Field(default=None)

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: str = Field(default="owner_local_default", index=True)
    source_text: Optional[str] = Field(default=None)
    intake_options: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    title: str = Field(index=True)
    status: str = Field(default="pending", index=True)
    language: str = Field(default="Unknown", index=True)
    difficulty_level: str = Field(default="Unrated", index=True)
    author: Optional[str] = Field(default=None, index=True)
    category: Optional[str] = Field(default=None, index=True)
    word_count: int = Field(default=0)
    completed_sentences: int = Field(default=0)
    completed_sentence_indices: Optional[List[int]] = Field(
        default_factory=list,
        sa_column=Column(JSON),
    )
    total_sentences: int = Field(default=0)
    estimated_time_minutes: int = Field(default=0)
    enrichment_stage: Optional[str] = Field(default="queued", index=True)
    error_message: Optional[str] = Field(default=None)
    optional_work: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))


class SentenceRecord(SQLModel, table=True):
    """Database record representation of an individual sentence."""

    __tablename__ = "sentences"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        Index("ix_sentences_owner_id_text_id", "owner_id", "text_id"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: str = Field(default="owner_local_default", index=True)
    text_id: int = Field(foreign_key="texts.id", index=True, ondelete="CASCADE")
    paragraph_index: int
    sentence_index: int
    original_text: str
    translation: Optional[str] = None
    alignment_metadata: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    translation_hints: Optional[List[Dict[str, Any]]] = Field(
        default_factory=list,
        sa_column=Column(JSON),
    )
    status: str = Field(default="pending", index=True)


class WordFrequencyRecord(SQLModel, table=True):
    """Word frequency counts extracted during preprocessing."""

    __tablename__ = "word_frequencies"  # pyright: ignore[reportAssignmentType]

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: str = Field(default="owner_local_default", index=True)
    text_id: int = Field(foreign_key="texts.id", index=True, ondelete="CASCADE")
    word: str = Field(index=True)
    count: int = Field(default=1)
    translation: Optional[str] = Field(default=None)
    forms: Optional[List[Dict[str, Any]]] = Field(default=None, sa_column=Column(JSON))


class DictionaryEntryRecord(SQLModel, table=True):
    """Saved account-language definition, independent of any source text."""

    __tablename__ = "dictionary_entries"  # pyright: ignore[reportAssignmentType]
    owner_id: str = Field(primary_key=True)
    language: str = Field(primary_key=True)
    word: str = Field(primary_key=True)
    definition: str
    alternate_definitions: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class LearnedWordRecord(SQLModel, table=True):
    """Account-language learning state independent of source texts and counts."""

    __tablename__ = "learned_words"  # pyright: ignore[reportAssignmentType]
    owner_id: str = Field(primary_key=True)
    language: str = Field(primary_key=True)
    word: str = Field(primary_key=True)
    learned_at: float


class PracticeSentenceRecord(SQLModel, table=True):
    """Generated practice sentences based on word frequencies."""

    __tablename__ = "practice_sentences"  # pyright: ignore[reportAssignmentType]

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: str = Field(default="owner_local_default", index=True)
    text_id: int = Field(foreign_key="texts.id", index=True, ondelete="CASCADE")
    sentence_index: int
    sentence: str
    translation: str
    alignment_metadata: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    translation_hints: Optional[List[Dict[str, Any]]] = Field(
        default_factory=list,
        sa_column=Column(JSON),
    )
