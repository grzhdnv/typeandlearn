"""Conservative leading-metadata boundaries; submitted source stays immutable."""
from dataclasses import dataclass
import re
import unicodedata

HEADER_POLICY = "leading-metadata-v1"
_LABEL = re.compile(r"^(title|titel|titre|titolo|título|author|autor|auteur|autore)\s*:\s*(.+)$", re.I)
_BYLINE = re.compile(r"^(?:by|von|par|di|por)\s+(.+)$", re.I)
_DATES = re.compile(r"\s*[([]\s*\d{3,4}\s*[-–—]\s*\d{0,4}\s*[)\]]\s*$")


@dataclass(frozen=True)
class HeaderBoundary:
    body_start: int = 0
    title: str | None = None
    author: str | None = None


def _lines(source: str) -> list[tuple[str, int, int]]:
    result = []
    offset = 0
    for raw in source.splitlines(keepends=True):
        result.append((raw.rstrip("\r\n").strip().lstrip("\ufeff"), offset, offset + len(raw)))
        offset += len(raw)
    return result


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def _value(text: str) -> tuple[str | None, str]:
    text = re.sub(r"^#{1,6}\s+", "", text)
    match = _LABEL.match(text)
    if match:
        label = match[1].casefold()
        return ("title" if label in {"title", "titel", "titre", "titolo", "título"} else "author", match[2].strip())
    match = _BYLINE.match(text)
    if match:
        return "author", match[1].strip()
    return None, text


def _name(text: str) -> bool:
    text = unicodedata.normalize("NFC", text)
    words = text.split()
    return (1 <= len(words) <= 8 and any(c.isupper() for c in text)
            and all(c.isalpha() or c in " .’'‐-" for c in text)
            and sum(w[0].isupper() for w in words if w) >= min(2, len(words)))


def _finish(source: str, lines: list[tuple[str, int, int]], index: int,
            title: str | None, author: str | None) -> HeaderBoundary:
    while index < len(lines) and not lines[index][0]:
        index += 1
    if index >= len(lines) or not any(c.isalpha() for c in source[lines[index][1]:]):
        return HeaderBoundary()  # Never strip the entire supplied text.
    return HeaderBoundary(lines[index][1], title, author)


def local_headers(source: str, title: str | None = None, author: str | None = None) -> HeaderBoundary:
    """Recognize labeled headers, dated bylines, or a known title/author pair.

    An unlabelled title alone needs a separate metadata claim: matching an inferred
    title to the opening verse is not sufficient evidence to remove that verse.
    """
    lines = _lines(source)
    first = next((i for i, line in enumerate(lines) if line[0]), len(lines))
    if first == len(lines):
        return HeaderBoundary()
    label, value = _value(lines[first][0])
    # Explicitly labeled headers/bylines can stand alone or appear in either order.
    if label:
        found: dict[str, str] = {}
        index = first
        for _ in range(4):
            if index >= len(lines):
                break
            role, item = _value(lines[index][0])
            if role is None or role in found or not item:
                break
            item = _DATES.sub("", item).strip() if role == "author" else item
            if role == "author" and not _name(item):
                break
            found[role] = item
            index += 1
            while index < len(lines) and not lines[index][0]:
                index += 1
        if found:
            return _finish(source, lines, index, found.get("title"), found.get("author"))
    # A title followed by a recognizable byline is strong evidence, even without
    # a blank separator. Do not guess an author merely from capitalization.
    second = first + 1
    while second < len(lines) and not lines[second][0]:
        second += 1
    if second < len(lines) and len(value) <= 180 and len(value.split()) <= 20:
        role, byline = _value(lines[second][0])
        clean_author = _DATES.sub("", byline).strip()
        known_pair = bool(title and author and _key(value) == _key(title)
                          and _key(clean_author) == _key(_DATES.sub("", author)))
        explicit_byline = role == "author" or _DATES.search(byline) is not None
        if (known_pair or explicit_byline) and _name(clean_author) and not value.endswith((".", "!", ";", ",")):
            return _finish(source, lines, second + 1, value, clean_author)
    return HeaderBoundary()


def could_have_headers(source: str) -> bool:
    """Only ambiguous, short standalone opening blocks wait for metadata review."""
    lines = _lines(source)
    first = next((i for i, line in enumerate(lines) if line[0]), len(lines))
    block = []
    index = first
    while index < len(lines) and lines[index][0]:
        block.append(lines[index][0])
        index += 1
    return bool(1 <= len(block) <= 4 and index < len(lines)
                and any(line[0] for line in lines[index:])
                and all(len(line) <= 180 for line in block)
                and not block[0].endswith((".", "!", ";", ",")))


def confirmed_headers(source: str, title: str | None, author: str | None,
                      proposed: list[str]) -> HeaderBoundary:
    """Accept only complete leading lines matching identified metadata, never body edits."""
    if not proposed or len(proposed) > 4:
        return HeaderBoundary()
    lines = _lines(source)
    index = next((i for i, line in enumerate(lines) if line[0]), len(lines))
    seen = set()
    for claim in proposed:
        while index < len(lines) and not lines[index][0]:
            index += 1
        if index >= len(lines) or _key(lines[index][0]) != _key(claim):
            return HeaderBoundary()
        role, value = _value(lines[index][0])
        clean_author = _DATES.sub("", value).strip()
        if role != "author" and title and _key(value) == _key(title):
            field = "title"
        elif role != "title" and author and _name(clean_author) and _key(clean_author) == _key(_DATES.sub("", author)):
            field = "author"
        else:
            return HeaderBoundary()
        if field in seen:
            return HeaderBoundary()
        seen.add(field)
        index += 1
    # Unmarked AI-confirmed headings must end at a blank paragraph boundary.
    if index < len(lines) and lines[index][0]:
        return HeaderBoundary()
    return _finish(source, lines, index, title if "title" in seen else None,
                   author if "author" in seen else None)
