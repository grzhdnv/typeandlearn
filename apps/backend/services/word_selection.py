"""Canonical vocabulary selection shared by readback and enrichment."""

import unicodedata

from models.texts import WordFrequencyRecord
from schemas.texts import TopWord

PRACTICE_PREVIEW_LIMIT = 15
EXERCISE_SEED_LIMIT = 15


CONTENT_POS = {"NOUN", "PROPN", "VERB", "ADJ", "ADV", "INTJ"}
FUNCTION_POS = {"DET", "ADP", "PRON", "AUX", "CCONJ", "SCONJ", "PART"}


def word_kind(pos: str) -> str:
    if pos in {"X", "", "_"}:
        return "unclassified"
    return "content" if pos in CONTENT_POS else "function" if pos in FUNCTION_POS else "other"


def filter_word_rows(frequencies: list[WordFrequencyRecord], kind: str,
                     *, include_legacy: bool = False) -> list[WordFrequencyRecord]:
    """Filter occurrences by role before grouping lemmas, preserving mixed roles."""
    if kind == "all":
        return frequencies
    selected = []
    for row in frequencies:
        if row.forms is None:
            if kind == "unclassified" or include_legacy:
                selected.append(row)
            continue
        forms = [form for form in row.forms if word_kind(form["pos"]) == kind]
        count = sum(form["count"] for form in forms)
        if count:
            selected.append(row.model_copy(update={"count": count, "forms": forms}))
    return selected


def collect_forms(frequencies: list[WordFrequencyRecord]) -> list[dict]:
    counts: dict[tuple[str, str, str | None], int] = {}
    for row in frequencies:
        for form in row.forms or []:
            key = (unicodedata.normalize("NFC", form["form"]), form["pos"], form.get("analysis_form"))
            counts[key] = counts.get(key, 0) + form["count"]
    return [{"form": form, "pos": pos, "count": count,
             **({"analysis_form": analysis_form} if analysis_form else {})}
            for (form, pos, analysis_form), count in sorted(
                counts.items(), key=lambda item: (item[0][0], item[0][1], item[0][2] or ""))]


def rank_words(frequencies: list[WordFrequencyRecord]) -> list[TopWord]:
    """Merge Unicode equivalents, preserving lexical case, then rank once.

    Prefer an existing definition on the canonical spelling, with stable legacy
    row ordering when equivalent forms have different saved definitions.
    """
    words: dict[str, TopWord] = {}
    ordered = sorted(frequencies, key=lambda row: (
        row.word != unicodedata.normalize("NFC", row.word), row.word, row.id or 0,
    ))
    for frequency in ordered:
        word = unicodedata.normalize("NFC", frequency.word)
        item = words.setdefault(word, TopWord(word=word))
        item.count += frequency.count
        if not item.translation and frequency.translation and frequency.translation.strip():
            item.translation = frequency.translation
    return sorted(words.values(), key=lambda item: (-item.count, item.word))


def select_top_words(frequencies: list[WordFrequencyRecord], limit: int = PRACTICE_PREVIEW_LIMIT,
                     learned: set[str] | None = None) -> list[TopWord]:
    """Select a bounded preview or exercise seed set from the full ranked vocabulary."""
    eligible = {word.word for word in rank_words(filter_word_rows(frequencies, "content", include_legacy=True))}
    # Selection favors lemmas with content uses; displayed counts still include
    # every occurrence of that lemma, matching account totals and saved counts.
    return [word for word in rank_words(frequencies)
            if word.word in eligible and word.word not in (learned or set())][:limit]
