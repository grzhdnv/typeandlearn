"""Paragraph-aware request planning and independent source-bound result validation."""
from dataclasses import dataclass, field
import json
import math

from pydantic import BaseModel, ConfigDict, StrictInt

from schemas.quality import GENERATION_POLICY_VERSION, SimpleIndexedTranslation
from schemas.texts import SentenceTranslation
from services.hint_validation import bind_simple_translation, source_tokens

CACHE_SUFFIX = ":paragraph-batch-v1"
# Reserve space for system instructions, tool schema, routing and request envelope.
REQUEST_OVERHEAD_BYTES = 8000
INPUT_OVERHEAD_TOKENS = 1800


@dataclass(frozen=True)
class BatchSentence:
    sentence_id: int
    paragraph_id: int
    text: str


@dataclass
class BatchResult:
    translations: dict[int, SentenceTranslation] = field(default_factory=dict)
    failed_ids: set[int] = field(default_factory=set)
    usage: object = None
    provider: str = ""
    model: str = ""


class BatchHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    word_indices: list[StrictInt]
    hint: str


class BatchAnnotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentence_id: StrictInt
    translation: str
    translation_hints: list[BatchHint]


class BatchAnnotations(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentences: list[BatchAnnotation]


def paragraph_context(text: str, limit: int = 4000) -> str:
    if len(text) <= limit:
        return text
    width = limit // 3
    middle = len(text) // 2
    return text[:width] + "\n…\n" + text[middle - width // 2:middle + width // 2] + "\n…\n" + text[-width:]


def batch_payload(items: list[BatchSentence], title: str, context: str,
                  paragraphs: dict[int, str], language: str) -> dict:
    return {"language": language, "title": title, "context": context,
            "paragraphs": {str(p): paragraph_context(paragraphs[p]) for p in dict.fromkeys(s.paragraph_id for s in items)},
            "sentences": [{"sentence_id": s.sentence_id, "paragraph_id": s.paragraph_id,
                           "sentence": s.text,
                           "source_tokens": {str(i): word for i, word in enumerate(source_tokens(s.text))}}
                          for s in items]}


def output_budget(items: list[BatchSentence]) -> int:
    # Same conservative per-occurrence allowance as singleton annotations, plus IDs.
    return 512 + 128 * len(items) + 64 * sum(len(source_tokens(s.text)) for s in items)


def plan_batches(items: list[BatchSentence], title: str, context: str,
                 paragraphs: dict[int, str], language: str, *, max_input_tokens: int,
                 max_request_bytes: int, max_output_tokens: int) -> list[list[BatchSentence]]:
    def fits(batch: list[BatchSentence]) -> bool:
        payload = json.dumps(batch_payload(batch, title, context, paragraphs, language),
                             ensure_ascii=False, separators=(",", ":"))
        # The payload becomes a JSON string inside the HTTP message envelope.
        # Include that escaping in the byte budget; models see the unescaped text.
        size = len(payload.encode())
        wire_size = len(json.dumps(payload, ensure_ascii=False).encode())
        return (wire_size + REQUEST_OVERHEAD_BYTES <= max_request_bytes
                and math.ceil(size / 3) + INPUT_OVERHEAD_TOKENS <= max_input_tokens
                and output_budget(batch) <= max_output_tokens)

    groups: list[list[BatchSentence]] = []
    for sentence in items:
        if not groups or groups[-1][-1].paragraph_id != sentence.paragraph_id:
            groups.append([])
        groups[-1].append(sentence)
    result: list[list[BatchSentence]] = []
    for group in groups:
        # Combine only two genuinely short adjacent paragraphs, never normal ones.
        short = sum(len(source_tokens(s.text)) for s in group) < 20
        previous_short = bool(result and sum(len(source_tokens(s.text)) for s in result[-1]) < 20)
        adjacent = bool(result and group[0].paragraph_id == result[-1][-1].paragraph_id + 1)
        if short and previous_short and adjacent and fits([*result[-1], *group]):
            result[-1].extend(group)
            continue
        current: list[BatchSentence] = []
        for sentence in group:
            if current and not fits([*current, sentence]):
                result.append(current)
                current = []
            current.append(sentence)
        if current:
            result.append(current)
    # A sentence is indivisible. An oversized singleton uses the existing singleton
    # path and its normal request/format guards rather than clipping source words.
    return result


def decode_batch(output: BatchAnnotations, items: list[BatchSentence]) -> BatchResult:
    expected = {s.sentence_id: s for s in items}
    result = BatchResult(failed_ids=set(expected))
    counts: dict[int, int] = {}
    for entry in output.sentences:
        counts[entry.sentence_id] = counts.get(entry.sentence_id, 0) + 1
    for entry in output.sentences:
        if entry.sentence_id not in expected or counts[entry.sentence_id] != 1:
            continue
        try:
            wire = SimpleIndexedTranslation.model_validate(entry.model_dump(exclude={"sentence_id"}))
            translation = bind_simple_translation(expected[entry.sentence_id].text, wire)
            setattr(translation, "quality_policy", GENERATION_POLICY_VERSION)
        except ValueError:
            continue
        result.translations[entry.sentence_id] = translation
        result.failed_ids.discard(entry.sentence_id)
    return result
