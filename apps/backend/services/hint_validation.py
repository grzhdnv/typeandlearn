"""Normalize hint spellings without inventing meanings; enforce word coverage."""

from collections import Counter
import re
import unicodedata

from schemas.texts import HintGroup, HintAlignment, HintLink, SentenceTranslation
from schemas.quality import IndexedSentenceTranslation, SimpleIndexedTranslation, SourceAlignedTranslation

def gloss_spans(group, gloss: str):
    """Match spans to the saved gloss. Spaces between spans carry no source meaning."""
    spans = group.english_spans
    if "".join(span.text for span in spans) == gloss:
        return spans
    if len(group.word_indices) == 1 and spans and all(span.word_indices == group.word_indices for span in spans):
        # One source owns the entire gloss, including alternatives or a transliterated name.
        return [spans[0].model_copy(update={"text": gloss})]
    result = []
    offset = 0
    for span in spans:
        piece = span.text.strip()
        if not piece:
            if span.word_indices:
                break
            continue
        start = offset
        while offset < len(gloss) and gloss[offset].isspace():
            offset += 1
        if not gloss.startswith(piece, offset):
            break
        if start < offset:
            result.append(span.model_copy(update={"text": gloss[start:offset], "word_indices": []}))
        result.append(span.model_copy(update={"text": piece}))
        offset += len(piece)
    else:
        if offset == len(gloss):
            return result
    raise ValueError("English span text must concatenate to the exact saved hint")


def bind_group_hints(source: str, draft) -> list[HintGroup]:
    """Validate occurrence coverage; a plain gloss highlights the whole group."""
    tokens = source_tokens(source)
    indices = [i for group in draft.translation_hints for i in group.word_indices]
    if Counter(indices) != Counter(range(len(tokens))):
        raise ValueError("Cover every source occurrence exactly once with valid IDs")
    hints = []
    notes_allowed = not any(getattr(g, "source_issue", None) for g in draft.translation_hints)
    for group in sorted(draft.translation_hints, key=lambda g: g.word_indices[0]):
        if group.word_indices != sorted(group.word_indices) or any(c in group.hint for c in "[]"):
            raise ValueError("Use ordered source IDs and plain English hints without markers")
        from schemas.optional_hints import validate_english_text
        if getattr(group, "source_issue", None):
            item = HintGroup(words=[tokens[i] for i in group.word_indices], hint="", available=False,
                source_indices=group.word_indices.copy(), reason=group.source_issue)
            item._source_indices = group.word_indices.copy()
            hints.append(item)
            continue
        meaning = validate_english_text(group.hint)
        if re.match(r"^(?:['’](?:m|re|s|ve|ll|d)\b|m\s+(?:glad|happy|pleased)\b)", meaning, re.I):
            raise ValueError("Use a complete English gloss, not a contraction fragment")
        letters = [c for c in meaning if c.isalpha()]
        if len(letters) == 1:
            literal = len(group.word_indices) == 1 and meaning.casefold() == tokens[group.word_indices[0]].casefold()
            if not literal and (meaning not in {"a", "A", "I"} or len(group.word_indices) > 1):
                raise ValueError("Provide the group's English meaning, not a single-letter placeholder")
        note = getattr(group, "grammar_note", None) if notes_allowed else None
        # A contraction in the English gloss does not make the source a contraction.
        if note and re.search(r"\bcontract(?:ion|ed)\b", note, re.I):
            forms = {"im", "am", "zum", "zur", "beim", "vom", "ins", "ans", "aufs", "übers", "durchs", "fürs", "ums"}
            if not any(tokens[i].casefold() in forms or any(a in tokens[i] for a in "'’") for i in group.word_indices):
                note = None
        item = HintGroup(words=[tokens[i] for i in group.word_indices], hint=group.hint.strip(),
                         kind="word" if len(group.word_indices) == 1 else "group", source_indices=group.word_indices.copy(),
                         grammar_note=note)
        if hasattr(group, "english_spans"):
            links = []
            if group.mode == "links":
                spans = gloss_spans(group, item.hint)
                represented = {i for span in spans for i in span.word_indices}
                if represented != set(group.word_indices):
                    raise ValueError("Every source member needs a meaningful gloss; use a shared unit for inseparable meanings")
                offset = 0
                owners = []
                for span in spans:
                    owners.append((offset, offset + len(span.text), set(span.word_indices)))
                    if span.word_indices:
                        links.append(HintLink(source_indices=span.word_indices,
                            target_ranges=[(offset, offset + len(span.text))]))
                    offset += len(span.text)
                for word in re.finditer(r"[^\W_]+(?:['’][^\W_]+)*", item.hint):
                    mappings = {frozenset(ids) for start, end, ids in owners
                                if start < word.end() and word.start() < end}
                    if len(mappings) > 1:
                        raise ValueError("Keep each English word or contraction under one shared source mapping")
            elif group.english_spans:
                raise ValueError("Whole-unit hints use an empty English span list")
            item.alignment = HintAlignment(mode=group.mode, links=links)
            item = HintGroup.model_validate(item.model_dump())
        item._source_indices = group.word_indices.copy()
        hints.append(item)
    return normalize_hints(source, hints, require_group_reasons=False)


APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "＇": "'", "‐": "-", "‑": "-"})


def word_key(value: str) -> str:
    value = unicodedata.normalize("NFC", value).translate(APOSTROPHES).strip()
    while value and unicodedata.category(value[0]).startswith("P"):
        value = value[1:]
    while value and unicodedata.category(value[-1]).startswith("P"):
        value = value[:-1]
    return value if any(c.isalnum() for c in value) else ""


def source_tokens(source: str) -> list[str]:
    """The authoritative occurrence list used for both prompting and coverage."""
    return [word_key(word) for word in source.split() if word_key(word)]


def normalize_hints(source: str, hints: list[HintGroup], *, require_group_reasons: bool = True) -> list[HintGroup]:
    source_words = source_tokens(source)
    expected = Counter(source_words)
    case_forms: dict[str, set[str]] = {}
    for word in source_words:
        case_forms.setdefault(word.casefold(), set()).add(word)
    normalized = []
    observed: Counter[str] = Counter()
    for group in hints:
        if not group.available:
            if require_group_reasons or group.hint or group.source_indices is None:
                raise ValueError("Unavailable hints require explicit source positions, no invented text, and the partial-hint path")
        elif not group.hint.strip():
            raise ValueError("Every hint group must have a nonempty English meaning")
        # Normalize source spellings before enforcing learning-hint granularity.
        pieces = [p for entry in group.words for p in entry.split() if word_key(p)]
        words: list[str] = []
        i = 0
        while i < len(pieces):
            raw = unicodedata.normalize("NFC", pieces[i]).translate(APOSTROPHES)
            key = word_key(raw)
            if key not in expected:
                # Join a split contraction only inside its existing meaning group.
                end = i + 1
                while end < len(pieces) and (raw.endswith("'") or pieces[end].translate(APOSTROPHES).startswith("'")):
                    raw += pieces[end].translate(APOSTROPHES)
                    end += 1
                    if word_key(raw) in expected:
                        key = word_key(raw)
                        i = end - 1
                        break
            forms = case_forms.get(key.casefold(), set())
            if key not in expected and len(forms) == 1:
                key = next(iter(forms))
            words.append(key)
            observed[key] += 1
            i += 1
        if not words:
            raise ValueError("Every hint group must contain source words")
        if group.source_indices is not None:
            ids = group.source_indices
            if ids != sorted(set(ids)) or any(i < 0 or i >= len(source_words) for i in ids) or [source_words[i] for i in ids] != words:
                raise ValueError("Hint occurrence IDs must match its exact source words")
        reason = group.reason.strip() if group.reason else None
        if require_group_reasons and len(words) > 1 and (group.kind == "word" or not reason):
            raise ValueError(
                "Hints must use minimal meaningful chunks, word-by-word by default. "
                "A multi-word group requires kind separable_verb, idiom, or construction "
                "and a reason identifying the exact expression and why a smaller split "
                "would misrepresent its contextual meaning. Ordinary phrases, clauses "
                "and poetic lines must be split into individual contextual hints. "
                "Do not copy a phrase translation onto each word."
            )
        item = HintGroup(words=words, hint=group.hint.strip(), kind=group.kind, reason=reason, review_kind=group.review_kind, source_indices=group.source_indices, available=group.available, alignment=group.alignment, grammar_note=group.grammar_note)
        item._source_indices = group._source_indices
        normalized.append(item)

    missing = sum((expected - observed).values())
    extra = sum((observed - expected).values())
    if missing or extra:
        remaining = observed.copy()
        missing_positions = []
        for position, word in enumerate(source_words, start=1):
            if remaining[word]:
                remaining[word] -= 1
            else:
                missing_positions.append(position)
        raise ValueError(f"Hints must cover each source word occurrence exactly once (missing={missing}, extra={extra}); missing source word positions (1-based): {missing_positions}. Keep source spellings, apostrophe words, and repeated occurrences. Recompute coverage instead of copying the previous answer.")
    return normalized


def bind_indexed_translation(source: str, draft: IndexedSentenceTranslation) -> SentenceTranslation:
    """Materialize exact source occurrences; never infer or repair their meanings."""
    if not draft.translation.strip():
        raise ValueError("The English translation must not be empty")
    tokens = source_tokens(source)
    observed = [index for hint in draft.translation_hints for index in hint.word_indices]
    if Counter(observed) != Counter(range(len(tokens))):
        missing = sorted(set(range(len(tokens))) - set(observed))
        raise ValueError(f"Cover every source index exactly once; missing indices: {missing}. No duplicate or out-of-range indices.")
    hints = []
    for hint in draft.translation_hints:
        item = HintGroup(words=[tokens[index] for index in hint.word_indices], hint=hint.hint,
                         kind=hint.kind, reason=hint.reason)
        item._source_indices = hint.word_indices.copy()
        hints.append(item)
    return SentenceTranslation(translation=draft.translation.strip(), translation_hints=normalize_hints(source, hints))


def bind_simple_translation(source: str, draft: SimpleIndexedTranslation) -> SentenceTranslation:
    """Check source coverage without asking models to classify or justify groups."""
    tokens = source_tokens(source)
    indices = [i for hint in draft.translation_hints for i in hint.word_indices]
    if Counter(indices) != Counter(range(len(tokens))):
        raise ValueError("Cover every source occurrence exactly once with valid indices")
    if not draft.translation.strip():
        raise ValueError("Translation cannot be empty")
    for hint in draft.translation_hints:
        markers = re.findall(r"\[(\d+(?:,\d+)*):", hint.hint)
        if markers:
            positions = {int(value) for marker in markers for value in marker.split(",")}
            expected_positions = set(range(1, len(hint.word_indices) + 1))
            if positions != expected_positions:
                raise ValueError(
                    f"English markers for a {len(hint.word_indices)}-source-word hint must cover "
                    f"exactly positions 1..{len(hint.word_indices)} within that SOURCE group, "
                    "not English word numbers. Use [1:wants to] for one source word, "
                    "or [1,2:brings] for a two-word inseparable unit."
                )
    hints = []
    for hint in draft.translation_hints:
        if hint.word_indices != sorted(hint.word_indices):
            raise ValueError("Keep source indices in order within each hint")
        item = HintGroup(words=[tokens[i] for i in hint.word_indices], hint=hint.hint,
                         kind="word" if len(hint.word_indices) == 1 else "group")
        item._source_indices = hint.word_indices.copy()
        hints.append(item)
    return SentenceTranslation(translation=draft.translation.strip(), translation_hints=normalize_hints(source, hints, require_group_reasons=False))


def bind_source_aligned_translation(source: str, draft: SourceAlignedTranslation) -> SentenceTranslation:
    """Validate one source-ID scheme and compile existing display markers locally."""
    tokens = source_tokens(source)
    indices = [i for hint in draft.translation_hints for i in hint.word_indices]
    if Counter(indices) != Counter(range(len(tokens))):
        raise ValueError("Cover every source occurrence exactly once with valid source IDs")
    if not draft.translation.strip():
        raise ValueError("Translation cannot be empty")
    hints = []
    for hint in sorted(draft.translation_hints, key=lambda item: item.word_indices[0]):
        if hint.word_indices != sorted(hint.word_indices):
            raise ValueError("Keep hint source IDs in source order")
        group = set(hint.word_indices)
        positions = {index: offset + 1 for offset, index in enumerate(hint.word_indices)}
        covered: set[int] = set()
        parts: list[str] = []
        previous = ""
        for span in hint.english_spans:
            text = span.text.strip()
            if not text or "[" in text or "]" in text:
                raise ValueError("English span text must be nonempty plain text without display-marker brackets")
            ids = span.source_indices
            if ids != sorted(set(ids)) or not set(ids) <= group:
                raise ValueError("English source_indices must be unique ordered IDs from this hint's word_indices; never English word numbers")
            covered.update(ids)
            rendered = f"[{','.join(str(positions[i]) for i in ids)}:{text}]" if ids else text
            separator = "" if not parts or text[0] in ",.;:!?%)]}”’" or previous[-1:] in "(“‘" else " "
            parts.append(separator + rendered)
            previous = text
        if covered != group:
            raise ValueError("English spans must collectively reference every source ID in their hint; an idiom can share one English span")
        item = HintGroup(words=[tokens[i] for i in hint.word_indices], hint="".join(parts),
                         kind="word" if len(group) == 1 else "group")
        item._source_indices = hint.word_indices.copy()
        hints.append(item)
    return SentenceTranslation(translation=draft.translation.strip(),
                               translation_hints=normalize_hints(source, hints, require_group_reasons=False))
