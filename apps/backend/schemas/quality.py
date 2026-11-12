"""Structured, bounded critique of generated learning content."""
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StrictInt, create_model



QUALITY_POLICY_VERSION = "semantic-review-v6-indexed"
GENERATION_POLICY_VERSION = "structural-generation-v1"


class QualityIssue(BaseModel):
    item_index: int = Field(ge=0)
    dimension: Literal["meaning", "hints", "naturalness", "difficulty", "task_fit"]
    explanation: str = Field(min_length=1, max_length=600)


class LearningQualityReview(BaseModel):
    approved: bool
    issues: list[QualityIssue] = Field(max_length=8)
    uncertainties: list[str] = Field(max_length=4)


class LearningQualityError(RuntimeError):
    """A bounded generation/review cycle could not approve a candidate."""


class PracticeDrafts(BaseModel):
    """Source-only exercise planning; annotations are generated separately."""
    class Draft(BaseModel):
        sentence: str = Field(min_length=1, max_length=600)

    sentences: list[Draft] = Field(min_length=5, max_length=5)


class ChunkCheck(BaseModel):
    hint_index: int = Field(ge=0)
    judgment: Literal["minimal", "overgrouped", "uncertain"]
    explanation: str = Field(min_length=1, max_length=300)


class HintMeaningCheck(BaseModel):
    hint_index: int = Field(ge=0)
    english_meaning: str = Field(min_length=1, max_length=200)
    language: Literal["english", "shared_form", "not_english", "uncertain"]
    meaning_supported: bool


class RelationCheck(BaseModel):
    relation_index: int = Field(ge=0)
    hint_indices: list[int] = Field(min_length=1)
    meaning_supported: bool
    explanation: str = Field(min_length=1, max_length=240)


class TranslationQualityReview(LearningQualityReview):
    source_meaning: str = Field(min_length=1, max_length=600)
    translation_supported: bool
    english_hints_supported: bool
    chunk_checks: list[ChunkCheck]
    hint_checks: list[HintMeaningCheck]
    relation_checks: list[RelationCheck] = Field(default_factory=list)


class ExerciseCheck(BaseModel):
    item_index: int = Field(ge=0)
    literal_meaning: str = Field(min_length=1, max_length=400)
    plausible: bool
    level_fit: bool
    meaningful_variation: bool


class PracticeQualityReview(LearningQualityReview):
    item_assessments: list[ExerciseCheck] = Field(min_length=5, max_length=5)


class SimpleIndexedHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    word_indices: list[int] = Field(min_length=1)
    hint: str = Field(min_length=1)


class SimpleIndexedTranslation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation: str = Field(min_length=1)
    translation_hints: list[SimpleIndexedHint] = Field(min_length=1)


def simple_annotation_schema(tokens: list[str]) -> type[SimpleIndexedTranslation]:
    if not tokens:
        raise ValueError("Annotation needs source occurrences")
    index_type = Annotated[int, Field(strict=True, ge=0, lt=len(tokens))]
    hint_type = create_model("SimpleHint", __base__=SimpleIndexedHint,
        word_indices=(list.__class_getitem__(index_type), Field(min_length=1, max_length=len(tokens))))
    return cast(type[SimpleIndexedTranslation], create_model("SimpleAnnotation", __base__=SimpleIndexedTranslation,
        translation_hints=(list.__class_getitem__(hint_type), Field(min_length=1, max_length=len(tokens)))))


class SourceEnglishSpan(BaseModel):
    """English unit linked only to sentence-global source occurrence IDs."""
    model_config = ConfigDict(extra="forbid")
    source_indices: list[StrictInt]
    text: str = Field(min_length=1)


class SourceAlignedHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    word_indices: list[StrictInt] = Field(min_length=1)
    english_spans: list[SourceEnglishSpan] = Field(min_length=1)


class SourceAlignedTranslation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation: str = Field(min_length=1)
    translation_hints: list[SourceAlignedHint] = Field(min_length=1)


def source_aligned_schema(tokens: list[str]) -> type[SourceAlignedTranslation]:
    if not tokens:
        raise ValueError("Annotation needs source occurrences")
    index_type = Annotated[int, Field(strict=True, ge=0, lt=len(tokens))]
    span_type = create_model("SourceSpan", __base__=SourceEnglishSpan,
        source_indices=(list.__class_getitem__(index_type), Field(max_length=len(tokens))))
    hint_type = create_model("SourceHint", __base__=SourceAlignedHint,
        word_indices=(list.__class_getitem__(index_type), Field(min_length=1, max_length=len(tokens))),
        english_spans=(list.__class_getitem__(span_type), Field(min_length=1)))
    return cast(type[SourceAlignedTranslation], create_model("SourceAnnotation", __base__=SourceAlignedTranslation,
        translation_hints=(list.__class_getitem__(hint_type), Field(min_length=1, max_length=len(tokens)))))


class IndexedHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    word_indices: list[int] = Field(min_length=1)
    hint: str = Field(min_length=1)
    kind: Literal["word", "separable_verb", "idiom", "construction"]
    reason: str | None


class IndexedSentenceTranslation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation: str = Field(min_length=1)
    translation_hints: list[IndexedHint] = Field(min_length=1)


def source_bound_translation_schema(tokens: list[str]) -> type[IndexedSentenceTranslation]:
    """Wire-only occurrence IDs; source spellings are reconstructed locally."""
    if not tokens:
        raise ValueError("Translation requires source-word occurrences")
    index_type = Annotated[int, Field(strict=True, ge=0, lt=len(tokens))]
    hint_type = create_model("SourceBoundHint", __base__=IndexedHint,
        word_indices=(list.__class_getitem__(index_type), Field(min_length=1, max_length=len(tokens))))
    return cast(type[IndexedSentenceTranslation], create_model("SourceBoundTranslation", __base__=IndexedSentenceTranslation,
        translation_hints=(list.__class_getitem__(hint_type), Field(min_length=1, max_length=len(tokens)))))


def single_item_review_schema(base: type[LearningQualityReview]) -> type[LearningQualityReview]:
    """Encode single-candidate issue addressing in the provider's output schema."""
    fields: dict[str, Any] = {"item_index": (Literal[0], ...)}
    if issubclass(base, (TranslationQualityReview, IndexedTranslationReview)):
        fields["hint_index"] = (int | None, Field(default=None, ge=0))
    issue_type = create_model("SingleItemIssue", __base__=QualityIssue, **fields)
    return cast(type[LearningQualityReview], create_model("SingleItemReview", __base__=base,
        issues=(list.__class_getitem__(issue_type), Field(max_length=8))))


class SourceWordEvidence(BaseModel):
    word_index: int = Field(ge=0)
    lemma: str = Field(min_length=1, max_length=80)
    role: str = Field(min_length=1, max_length=160)
    meaning: str = Field(min_length=1, max_length=200)


class SourceRelationEvidence(BaseModel):
    word_indices: list[int] = Field(min_length=1)
    meaning: str = Field(min_length=1, max_length=300)


class SourceEvidence(BaseModel):
    source_meaning: str = Field(min_length=1, max_length=600)
    words: list[SourceWordEvidence]
    relations: list[SourceRelationEvidence]
    unresolved_references: list[str] = Field(max_length=4)


class SourceContribution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lemma: str = Field(min_length=1, max_length=80)
    role: str = Field(min_length=1, max_length=160)
    meaning: str = Field(min_length=1, max_length=200)


class IndexedSourceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_meaning: str = Field(min_length=1, max_length=600)
    words: BaseModel
    relations: list[SourceRelationEvidence]
    unresolved_references: list[str] = Field(max_length=4)


def source_bound_evidence_schema(count: int) -> type[IndexedSourceEvidence]:
    if count < 1:
        raise ValueError("Source evidence requires source occurrences")
    fields: dict[str, Any] = {str(i): (SourceContribution, ...) for i in range(count)}
    words_type = create_model("SourceContributions", __config__=ConfigDict(extra="forbid"), **fields)
    return cast(type[IndexedSourceEvidence], create_model("BoundSourceEvidence", __base__=IndexedSourceEvidence,
        words=(words_type, ...)))


def decode_source_evidence(output: IndexedSourceEvidence) -> SourceEvidence:
    data = output.model_dump()
    data["words"] = [{"word_index": int(index), **entry} for index, entry in data["words"].items()]
    return SourceEvidence.model_validate(data)


def _review_schema_order(schema: dict[str, Any]) -> None:
    properties = schema.get("properties", {})
    order = ("source_meaning", "hint_checks", "chunk_checks", "relation_checks", "translation_supported", "english_hints_supported", "issues", "uncertainties", "approved")
    schema["properties"] = {key: properties[key] for key in order if key in properties}


class IndexedTranslationReview(LearningQualityReview):
    model_config = ConfigDict(json_schema_extra=_review_schema_order)
    source_meaning: str = Field(min_length=1, max_length=600)
    translation_supported: bool
    english_hints_supported: bool
    hint_checks: BaseModel
    chunk_checks: BaseModel
    relation_checks: BaseModel


def source_bound_review_schema(count: int, groups: list[int], relations: int) -> type[IndexedTranslationReview]:
    """Required map keys carry audit addressing; the model supplies judgments only."""
    def assessment(name: str, base: type[BaseModel], omit: set[str]) -> type[BaseModel]:
        fields: dict[str, Any] = {k: (v.annotation, v) for k, v in base.model_fields.items() if k not in omit}
        return create_model(name, __config__=ConfigDict(extra="forbid"), **fields)
    hint = assessment("HintAssessment", HintMeaningCheck, {"hint_index"})
    chunk = assessment("ChunkAssessment", ChunkCheck, {"hint_index"})
    relation = assessment("RelationAssessment", RelationCheck, {"relation_index", "hint_indices"})
    def keyed(name: str, indices: list[int], entry: type[BaseModel]) -> type[BaseModel]:
        fields: dict[str, Any] = {str(i): (entry, ...) for i in indices}
        return create_model(name, __config__=ConfigDict(extra="forbid"), **fields)
    def keyed_field(name: str, indices: list[int], entry: type[BaseModel]) -> tuple[Any, Any]:
        # Groq rejects transformed empty objects with required but no properties.
        # An empty bounded array conveys exactly the same absence of checks.
        return (keyed(name, indices, entry), ...) if indices else (list[str], Field(max_length=0))
    return cast(type[IndexedTranslationReview], create_model("BoundTranslationReview", __base__=IndexedTranslationReview,
        hint_checks=keyed_field("HintAssessments", list(range(count)), hint),
        chunk_checks=keyed_field("ChunkAssessments", groups, chunk),
        relation_checks=keyed_field("RelationAssessments", list(range(relations)), relation)))


def decode_translation_review(output: IndexedTranslationReview, relation_hints: list[list[int]]) -> TranslationQualityReview:
    data = output.model_dump()
    for field, index_name in (("hint_checks", "hint_index"), ("chunk_checks", "hint_index"), ("relation_checks", "relation_index")):
        data[field] = [{index_name: int(key), **value,
                       **({"hint_indices": relation_hints[int(key)]} if field == "relation_checks" else {})}
                      for key, value in (data[field].items() if isinstance(data[field], dict) else [])]
    return cast(TranslationQualityReview, single_item_review_schema(TranslationQualityReview).model_validate(data))
