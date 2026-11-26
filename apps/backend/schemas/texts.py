"""Pydantic models for text domain and API payloads."""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StrictInt, field_validator, model_validator

from core.metadata import CategoryMetadata, OptionalMetadata
from schemas.imports import SourceImport


class HintLink(BaseModel):
    """Global source occurrence IDs mapped to half-open code-point ranges in hint text."""
    model_config = ConfigDict(extra="forbid")
    source_indices: list[StrictInt] = Field(min_length=1)
    target_ranges: list[tuple[StrictInt, StrictInt]] = Field(min_length=1)


class HintAlignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["hint-links-v1"] = "hint-links-v1"
    offset_unit: Literal["unicode_codepoint"] = "unicode_codepoint"
    mode: Literal["links", "unit"]
    links: list[HintLink] = Field(default_factory=list)


class HintGroup(BaseModel):
    """A minimal meaningful source chunk and its contextual English hint."""

    words: List[str]
    hint: str
    available: bool = Field(default=True, exclude_if=lambda value: value is True)
    kind: Literal["word", "separable_verb", "idiom", "construction", "group"] = "word"
    reason: Optional[str] = None
    review_kind: Literal["source", "hint"] | None = Field(default=None, exclude_if=lambda value: value is None)
    grammar_note: str | None = Field(default=None, max_length=180, exclude_if=lambda value: value is None)
    source_indices: list[StrictInt] | None = Field(default=None, exclude_if=lambda value: value is None)
    alignment: HintAlignment | None = Field(default=None, exclude_if=lambda value: value is None)
    _source_indices: list[int] | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def validate_alignment(self):
        if self.alignment is None:
            return self
        ids = self.source_indices
        if ids is None or ids != sorted(set(ids)) or any(i < 0 for i in ids) or len(ids) != len(self.words):
            raise ValueError("Structured hints require ordered exact source occurrence IDs")
        if not self.available or not self.hint.strip():
            raise ValueError("Unavailable hints cannot claim highlighting links")
        if self.alignment.mode == "unit" and self.alignment.links:
            raise ValueError("A whole-unit hint has no individual word links")
        for link in self.alignment.links:
            if link.source_indices != sorted(set(link.source_indices)) or not set(link.source_indices) <= set(ids):
                raise ValueError("Links must address occurrences in their own hint group")
            if any(not 0 <= a < b <= len(self.hint) for a, b in link.target_ranges):
                raise ValueError("Hint ranges must address exact Unicode code points in the saved hint")
            if len(set(link.target_ranges)) != len(link.target_ranges):
                raise ValueError("Duplicate hint ranges are not permitted")
        return self


class AlignmentMetadata(BaseModel):
    """Structural evidence, never a claim of linguistic acceptance.

    Ranges in the raw Azure projection are inclusive. They are interpreted as Python
    Unicode code points only for BMP source/target text; astral text is not interpreted.
    Coverage counts linked alphanumeric characters in the raw provider links.
    """
    mode: Literal["aligned", "partial", "unavailable", "manual"]
    source_coverage: float | None = Field(default=None, ge=0, le=1)
    target_coverage: float | None = Field(default=None, ge=0, le=1)
    derivation_version: str
    review_reason: str | None = None
    raw_projection: str | None = None
    offset_unit: Literal["unicode_codepoint_bmp", "uninterpreted"] = "uninterpreted"


class OptionalWork(BaseModel):
    status: Literal["pending", "ready", "partial", "failed", "skipped", "unknown"] = "unknown"
    error: str | None = None


class Readiness(BaseModel):
    source: Literal["pending", "ready"] = "pending"
    translations: Literal["pending", "partial", "ready"] = "pending"
    hints: Literal["pending", "partial", "ready", "unavailable"] = "pending"
    exercises: OptionalWork = Field(default_factory=OptionalWork)
    dictionary: OptionalWork = Field(default_factory=OptionalWork)


class Sentence(BaseModel):
    """A sentence in the source text with translation metadata."""

    index: int
    text: str
    translation: str
    translation_hints: List[HintGroup]
    alignment_metadata: AlignmentMetadata | None = None
    hint_status: Literal["missing", "queued", "generating", "failed", "ready", "partial", "unavailable"] = "missing"


class Paragraph(BaseModel):
    """A paragraph composed of source sentences."""

    index: int
    sentences: List[Sentence]


class PracticeSentence(BaseModel):
    """A generated practice sentence and its translation metadata."""

    index: int
    sentence: str
    translation: str
    translation_hints: List[HintGroup]
    alignment_metadata: AlignmentMetadata | None = None
    hint_status: Literal["missing", "queued", "generating", "failed", "ready", "partial", "unavailable"] = "missing"


class TopWord(BaseModel):
    """A top frequency word and its dictionary translation."""
    
    word: str
    translation: Optional[str] = None
    count: int = 0
    language_count: int = 0


class WorkItem(BaseModel):
    id: int
    operation: str
    state: str
    sentence_id: int | None = None
    sentence_number: int | None = None
    exercise_index: int | None = None
    retry_at: str | None = None
    error_code: str | None = None
    message: str | None = None
    attempts: int = 0


class WorkflowControl(BaseModel):
    action: Literal["pause", "resume", "retry", "prioritize"]
    job_id: int | None = None
    acknowledge_possible_duplicate_billing: bool = False


class TextData(BaseModel):
    """Canonical stored representation of one text unit."""

    id: Optional[int] = None
    source_text: Optional[str] = None
    source_import: SourceImport | None = None
    title: str
    status: str
    language: str = "Unknown"
    difficulty_level: str = "Unrated"
    author: OptionalMetadata = None
    category: CategoryMetadata = None
    word_count: int = 0
    completed_sentences: int = 0
    total_sentences: int = 0
    estimated_time_minutes: int = 0
    completed_sentence_indices: List[int] = Field(default_factory=list)
    readiness: Readiness = Field(default_factory=Readiness)
    work: list[WorkItem] = Field(default_factory=list)
    workflow_paused: bool = False
    original_paragraphs: List[Paragraph]
    practice_sentences: List[PracticeSentence]
    top_words: List[TopWord] = []
    enrichment_stage: Optional[str] = "queued"
    error_message: Optional[str] = None


class SentenceTranslation(BaseModel):
    """LLM response schema for a single sentence translation."""

    model_config = ConfigDict(extra="allow")
    
    translation: str
    translation_hints: List[HintGroup]
    alignment_metadata: AlignmentMetadata | None = None


class PracticeSentencesResponse(BaseModel):
    """LLM response schema for generating practice sentences."""

    model_config = ConfigDict(extra="allow")
    
    class GeneratedSentence(BaseModel):
        sentence: str
        translation: str
        translation_hints: List[HintGroup]
        alignment_metadata: AlignmentMetadata | None = None
        
    sentences: List[GeneratedSentence]


class GeneratedMetadata(BaseModel):
    """LLM response schema for generating metadata."""
    title: str
    difficulty_level: str
    language: str = "Unknown"
    author: OptionalMetadata = None
    category: CategoryMetadata = None
    header_lines: list[str] = Field(default_factory=list, max_length=4)


class FilteredWordsResponse(BaseModel):
    """LLM response schema for filtering meaningful words."""
    
    class FilteredWord(BaseModel):
        word: str
        count: int
        
    words: List[FilteredWord]



class TextUploadRequest(BaseModel):
    """Request payload for submitting raw text content."""

    text: str
    submission_id: str | None = Field(default=None, min_length=1, max_length=100)
    source_import: SourceImport | None = None
    language: Optional[str] = None
    title: Optional[str] = None
    difficulty_level: Optional[str] = None
    author: OptionalMetadata = None
    category: CategoryMetadata = None
    filtering_method: str = "spacy"


class TextUpdateRequest(BaseModel):
    """Request payload for updating text metadata."""

    reprocess_language: bool = False

    title: Optional[str] = None
    language: Optional[str] = None
    difficulty_level: Optional[str] = None
    author: OptionalMetadata = None
    category: CategoryMetadata = None


class AnnotationUpdateRequest(BaseModel):
    """Edit text only; source occurrences and grouping stay server-owned."""

    model_config = ConfigDict(extra="forbid")
    target_type: Literal["original", "generated"]
    sentence_index: int = Field(ge=0)
    source: str = Field(min_length=1)
    expected_translation: str
    expected_hints: list[str]
    translation: str = Field(min_length=1, max_length=10000)
    hints: list[str | None] = Field(max_length=2000)

    @field_validator("translation")
    @classmethod
    def valid_translation(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Translation cannot be empty")
        return value.strip()

    @field_validator("hints")
    @classmethod
    def valid_hints(cls, values: list[str | None]) -> list[str | None]:
        if any(value is not None and (not value.strip() or len(value) > 2000) for value in values):
            raise ValueError("Each hint needs nonempty text of at most 2000 characters")
        return [value.strip() if value is not None else None for value in values]


class RegenerateWordsRequest(BaseModel):
    """Request payload for regenerating word frequencies."""
    
    filtering_method: str = "spacy"


class ProgressUpdateRequest(BaseModel):
    """Request payload for updating reading progress."""

    sentence_index: int


class TextTitle(BaseModel):
    """Compact text identifier and title pair."""

    has_active_work: bool = False
    id: str
    title: str
    status: str
    language: str = "Unknown"
    difficulty_level: str = "Unrated"
    author: OptionalMetadata = None
    category: CategoryMetadata = None
    word_count: int = 0
    completed_sentences: int = 0
    total_sentences: int = 0
    estimated_time_minutes: int = 0
    enrichment_stage: Optional[str] = "queued"
    error_message: Optional[str] = None


class TextsResponse(BaseModel):
    """API response containing all text entries."""

    message: str
    data: List[TextData]


class TitlesResponse(BaseModel):
    """API response containing text titles only."""

    message: str
    titles: List[TextTitle]


class TextResponse(BaseModel):
    """API response containing one text entry."""

    message: str
    data: TextData


class UploadResponse(BaseModel):
    """API response for successful text upload requests."""

    message: str
    text: str
    id: Optional[int] = None


class DeleteResponse(BaseModel):
    """API response for successful text deletion requests."""

    message: str
    deleted_text: TextData


class HintRequest(BaseModel):
    target_type: Literal["original", "generated"] = "original"
    sentence_index: int = Field(ge=0)
    retry: bool = False
