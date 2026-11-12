"""Formatting-only alignment of existing hints, with exact wording preservation."""

import re
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MARKER = re.compile(r"\[(\d+(?:,\d+)*):([^\[\]]+)\]")


def plain_hint(value: str) -> str:
    return MARKER.sub(lambda match: match[2], value)


def validate_alignment(original: str, aligned: str, word_count: int) -> None:
    if plain_hint(aligned) != plain_hint(original):
        raise ValueError("Alignment must preserve every character of the existing hint")
    if MARKER.search(original) and aligned != original:
        raise ValueError("Keep existing alignment unchanged")
    covered: set[int] = set()
    for match in MARKER.finditer(aligned):
        positions = [int(value) for value in match[1].split(",")]
        if len(set(positions)) != len(positions) or any(value < 1 or value > word_count for value in positions):
            raise ValueError("Alignment positions must address unique source words within this hint group")
        covered.update(positions)
    if covered != set(range(1, word_count + 1)):
        raise ValueError("Add English alignment for every source word; use joint positions for inseparable units")
    # Reject dangling/malformed new markers while preserving literal old brackets.
    if "[" in MARKER.sub("", aligned) and MARKER.sub("", aligned).count("[") > original.count("["):
        raise ValueError("Use complete [1:English span] markers")


def alignment_schema(hints: list[dict]) -> type[BaseModel]:
    class AlignedHints(BaseModel):
        model_config = ConfigDict(extra="forbid")
        hints: list[str]

        @model_validator(mode="after")
        def preserve_hints(self) -> Self:
            if len(self.hints) != len(hints):
                raise ValueError("Return exactly one hint string for each supplied group, in order")
            for index, (old, new) in enumerate(zip(hints, self.hints, strict=True)):
                try:
                    validate_alignment(old["hint"], new, sum(len(word.split()) for word in old["words"]))
                except ValueError as error:
                    raise ValueError(f"Hint {index + 1}: {error}") from error
            return self

    return AlignedHints


class HintTokenSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    positions: list[int] = Field(min_length=1)


def mark_token_spans(original: str, spans: list[HintTokenSpan], word_count: int) -> str:
    tokens = list(re.finditer(r"\S+", original))
    placements = []
    for span in spans:
        if span.first > span.last or span.last > len(tokens):
            raise ValueError("first/last must address an ordered span of the numbered hint_tokens")
        placements.append((tokens[span.first - 1].start(), tokens[span.last - 1].end(), span.positions))
    placements.sort()
    pieces = []
    offset = 0
    for start, end, positions in placements:
        if start < offset:
            raise ValueError("Hint token spans must not overlap")
        pieces.extend((original[offset:start], f"[{','.join(map(str, positions))}:{original[start:end]}]"))
        offset = end
    pieces.append(original[offset:])
    result = "".join(pieces)
    validate_alignment(original, result, word_count)
    return result


def token_alignment_schema(hints: list[dict]) -> type[BaseModel]:
    class TokenAlignment(BaseModel):
        model_config = ConfigDict(extra="forbid")
        alignments: list[list[HintTokenSpan]]

        @model_validator(mode="after")
        def numbered_tokens_only(self) -> Self:
            if len(self.alignments) != len(hints):
                raise ValueError("Return one span array per hint group, in the supplied order")
            for index, (hint, spans) in enumerate(zip(hints, self.alignments, strict=True)):
                try:
                    mark_token_spans(hint["hint"], spans, sum(len(word.split()) for word in hint["words"]))
                except ValueError as error:
                    raise ValueError(f"Group {index + 1}: {error}") from error
            return self

    return TokenAlignment
