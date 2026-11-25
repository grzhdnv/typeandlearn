"""Project recorded provider links into exact displayed hint text; never infer missing links."""
import re
from typing import Literal

from schemas.texts import HintAlignment, HintLink
from services.hint_validation import word_key


def intersects(left, right):
    return left[0] < right[1] and right[0] < left[1]


def azure_hint_alignment(packet: dict, target: str, links: list, indices: list[int], pieces: list) -> tuple[HintAlignment, Literal["word", "group", "separable_verb", "idiom"]]:
    source = packet["source"]
    occurrences = [(m.start(), m.end()) for m in re.finditer(r"\S+", source) if word_key(m.group())]
    group_ids = set(indices)
    joint_units = []
    kind: Literal["word", "group", "separable_verb", "idiom"] = "word" if len(indices) == 1 else "group"
    for chunk in packet["chunks"]:
        chunk_ids = {i for i, span in enumerate(occurrences) if any(intersects(span, r) for r in chunk["source_ranges"])}
        if chunk.get("kind") == "idiom" and chunk_ids <= group_ids:
            return HintAlignment(mode="unit"), "idiom"
        for unit in chunk.get("joint_units", []):
            ranges = [r for token_id, r in zip(chunk["token_ids"], chunk["source_ranges"], strict=True) if token_id in unit]
            ids = {i for i, span in enumerate(occurrences) if any(intersects(span, r) for r in ranges)}
            if ids and ids <= group_ids:
                joint_units.append(ids)
                kind = "separable_verb"
    # Local display offsets refer to the exact joined gloss, not the full translation.
    display_pieces = []
    offset = 0
    for a, b in pieces:
        display_pieces.append((a, b, offset))
        offset += b - a + len(" … ")
    target_words = [(m.start(), m.end()) for m in re.finditer(r"[^\W_]+(?:['’‐‑-][^\W_]+)*", target)]
    projected: dict[tuple, set] = {}
    for a, b, c, d in links:
        ids = {i for i in indices if intersects(occurrences[i], (a, b))
               and any(ch.isalnum() for ch in source[max(a, occurrences[i][0]):min(b, occurrences[i][1])])}
        if not ids:
            continue
        for unit in joint_units:
            if ids & unit:
                ids |= unit
        words = [span for span in target_words if intersects(span, (c, d))]
        if words:
            c, d = min(c, words[0][0]), max(d, words[-1][1])
        for start, end, local in display_pieces:
            left, right = max(c, start), min(d, end)
            if left < right:
                projected.setdefault(tuple(sorted(ids)), set()).add((local + left - start, local + right - start))
    return HintAlignment(mode="links", links=[HintLink(source_indices=list(ids), target_ranges=sorted(ranges))
        for ids, ranges in sorted(projected.items())]), kind
