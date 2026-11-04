"""Source-preserving vocabulary analysis for German internal apostrophes.

Keep the sentence/token pipeline untouched. A second local contextual pass can
recover omitted-e adjective forms; unsupported elisions remain intact and
unclassified instead of becoming invented fragment words.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterator

APOSTROPHES = "'’ʼ"
LETTERS = r"(?:[^\W\d_]|[\u0300-\u036f])+"
ELISION = re.compile(rf"(?<![\w\u0300-\u036f]){LETTERS}(?:[{APOSTROPHES}]{LETTERS})+(?![\w\u0300-\u036f])")
ADJECTIVE_ENDINGS = ("e", "en", "em", "er", "es")
# Omitted unstressed e in inflected -er/-el adjectives, not arbitrary omitted
# letters (e.g. heil'ge omits i and must never become the invented heilege).
E_ELISION = re.compile(rf"{LETTERS}[{APOSTROPHES}][rl](?:e|en|em|er|es)", re.IGNORECASE)


@dataclass(frozen=True)
class VocabularyToken:
    form: str
    lemma: str
    pos: str
    analysis_form: str | None = None


def vocabulary_tokens(doc: Any, nlp: Any, language: str) -> Iterator[VocabularyToken]:
    groups = []
    if language.strip().lower() == "german":
        for match in ELISION.finditer(doc.text):
            # Clitic 's is a separate grammatical unit (e.g. hab's). Preserve
            # the language tokenizer's contraction analysis rather than merge it.
            if re.split(rf"[{APOSTROPHES}]", match.group())[-1].lower() == "s":
                continue
            span = doc.char_span(match.start(), match.end())
            if span is not None:
                groups.append((match, span))
    replacements = list(doc.text)
    recoverable = {match.start() for match, _ in groups if E_ELISION.fullmatch(match.group())}
    for match, _ in groups:
        if match.start() not in recoverable:
            continue
        for position in range(match.start(), match.end()):
            if replacements[position] in APOSTROPHES:
                replacements[position] = "e"
    expanded_doc = nlp("".join(replacements)) if recoverable else None
    by_start = {span.start: (match, span) for match, span in groups}
    skip_until = 0
    for token in doc:
        if token.i < skip_until:
            continue
        if token.i in by_start:
            match, span = by_start[token.i]
            skip_until = span.end
            source = unicodedata.normalize("NFC", match.group())
            candidate = (expanded_doc.char_span(match.start(), match.end())
                         if expanded_doc is not None and match.start() in recoverable else None)
            if candidate is not None and len(candidate) == 1:
                analysis = candidate[0]
                lemma = unicodedata.normalize("NFC", analysis.lemma_).lower()
                expanded = unicodedata.normalize("NFC", analysis.text).lower()
                # Only accept a locally predicted adjective whose full form
                # agrees with a regular adjective inflection of the predicted
                # lemma. Never expand arbitrary contractions by spelling alone.
                if (analysis.pos_ == "ADJ" and lemma.isalpha() and lemma.endswith(("er", "el"))
                        and expanded in {lemma + ending for ending in ADJECTIVE_ENDINGS}):
                    yield VocabularyToken(source, lemma, "ADJ", unicodedata.normalize("NFC", analysis.text))
                    continue
            if len(span) == 1 and span[0].pos_ not in {"X", "PUNCT", "SPACE", ""}:
                yield VocabularyToken(source, span[0].lemma_.strip() or source, span[0].pos_)
            else:
                yield VocabularyToken(source, source, "X")
            continue
        if token.is_punct or token.is_space or not any(char.isalpha() for char in token.text):
            continue
        yield VocabularyToken(token.text, token.lemma_.strip() or token.text, token.pos_ or "X")
