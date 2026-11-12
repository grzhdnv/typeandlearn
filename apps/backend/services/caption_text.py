"""Extract speech from caption display frames and form readable draft paragraphs."""
from dataclasses import dataclass
import html
import re

from schemas.imports import CaptionCue


MAX_TEXT = 200_000
MAX_CUES = 20_000
# Remove known non-speech labels only; bracketed spoken/editorial words survive.
SOUND_LABEL = re.compile(
    r"\[\s*(?:musik|music|musique|música|musica|applaus|applause|aplausos|"
    r"lachen|laughter|gelächter|laughing|rires|risas|risate|"
    r"stille|silence|inaudible|unverständlich|unintelligible)\s*\]", re.I,
)
TIMESTAMP = r"(?:\d{2}:)?\d{2}:\d{2}\.\d{3}"
INLINE_TIME = re.compile(r"<(?P<time>" + TIMESTAMP + r")>")
CUE = re.compile(
    r"^(?P<start>" + TIMESTAMP + r") --> (?P<end>" + TIMESTAMP
    + r")[^\n]*\n(?P<body>.*?)(?=\n[ \t]*\n|\Z)", re.M | re.S,
)
SENTENCE_END = re.compile(r"[.!?…][\"'»”’)]*$")
QUESTION_END = re.compile(r"[?][\"'»”’)]*$")
ABBREVIATIONS = {"z.b.", "bzw.", "usw.", "dr.", "prof.", "mr.", "mrs.", "ms.", "e.g.", "i.e."}


class CaptionError(ValueError):
    """Malformed or oversized caption content."""


@dataclass
class Speech:
    start: float
    end: float
    text: str
    speaker: str = ""
    section: bool = False


def seconds(value: str) -> float:
    fields = [float(field) for field in value.split(":")]
    return sum(number * 60 ** i for i, number in enumerate(reversed(fields)))


def plain(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", value)).split())


def paragraphs(speech: list[Speech]) -> str:
    """Use speech pauses, speaker labels and bounded sentence groups; never paraphrase."""
    result: list[str] = []
    current: list[str] = []
    previous: Speech | None = None

    def flush() -> None:
        if current:
            result.append(" ".join(current))
            current.clear()

    for segment in speech:
        text = " ".join(SOUND_LABEL.sub("", segment.text).split())
        if not text:
            continue
        if previous:
            gap = segment.start - previous.end
            speaker_changed = bool(segment.speaker and previous.speaker and segment.speaker != previous.speaker)
            ended = bool(current and SENTENCE_END.search(current[-1]))
            if segment.section or speaker_changed or gap >= 1.5 or (gap >= .65 and ended and len(current) >= 20):
                flush()
        for word in text.split():
            current.append(word)
            sentence_end = bool(SENTENCE_END.search(word)) and word.lower() not in ABBREVIATIONS
            if (QUESTION_END.search(word) and len(current) >= 20) or (sentence_end and len(current) >= 60) or len(current) >= 140:
                flush()
        previous = segment
    flush()
    return "\n\n".join(result)


def parse_vtt(content: str) -> tuple[str, list[CaptionCue]]:
    """Keep raw cues; suppress display redraws using line structure and timed words.

    YouTube's rolling VTT emits a timed line, a 10ms frozen repaint of that line,
    then the same line above the next timed line. Their times TOUCH rather than
    overlap, so ordinary word-overlap deduplication cannot handle these frames.
    """
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    rolling = bool(INLINE_TIME.search(content))
    cues: list[CaptionCue] = []
    speech: list[Speech] = []
    previous_lines: list[str] = []
    previous_end = -1.0
    previous_words: list[str] = []
    section = False
    for match in CUE.finditer(content):
        start, end = seconds(match["start"]), seconds(match["end"])
        if end < start:
            raise CaptionError("YouTube returned invalid caption timings. Paste its transcript instead.")
        raw_lines = [line for line in match["body"].splitlines() if plain(line)]
        lines = [plain(line) for line in raw_lines]
        if not lines:
            # A cleared caption window must not cause genuine later repetition to disappear.
            previous_lines = []
            previous_words = []
            previous_end = end
            continue
        raw_text = " ".join(lines)
        cues.append(CaptionCue(start=start, end=end, text=raw_text))
        if len(cues) > MAX_CUES:
            raise CaptionError("The transcript is too long. Paste a shorter excerpt instead.")
        nearby = -.05 <= start - previous_end <= .05
        selected = list(range(len(lines)))
        if rolling:
            # Only frozen flash frames and the TOP carried rows are discarded.
            # A newly spoken identical bottom row remains, even if its words repeat.
            if nearby and end - start <= .025 and lines == previous_lines[-len(lines):]:
                selected = []
            elif nearby and previous_lines:
                carry = next((n for n in range(min(len(previous_lines), len(lines) - 1), 0, -1)
                              if previous_lines[-n:] == lines[:n]), 0)
                selected = selected[carry:]
        elif speech and start < previous_end:
            # Generic overlapping subtitle windows without per-word timestamps.
            words = raw_text.split()
            overlap = next((n for n in range(min(len(previous_words), len(words)), 0, -1)
                            if previous_words[-n:] == words[:n]), 0)
            addition = words[overlap:]
            if addition:
                speech.append(Speech(start, end, " ".join(addition), section=section))
                section = False
            previous_lines, previous_words, previous_end = lines, words, end
            continue
        for index in selected:
            line = raw_lines[index]
            times = [seconds(item["time"]) for item in INLINE_TIME.finditer(line)]
            # Display duration can include several seconds of silence. The final
            # word timestamp gives a better speech endpoint for paragraph pauses.
            speech_end = min(end, max(times) + .45) if times else end
            voice = re.search(r"<v(?:\.[^ >]+)*\s+([^>]+)>", line)
            cleaned = " ".join(SOUND_LABEL.sub("", lines[index]).split())
            if cleaned:
                speech.append(Speech(start, speech_end, cleaned, voice[1] if voice else "", section))
                section = False
            elif SOUND_LABEL.search(lines[index]):
                section = True
        previous_lines, previous_words, previous_end = lines, raw_text.split(), end
    text = paragraphs(speech)
    if not text:
        raise CaptionError("No readable captions found. Paste the transcript instead.")
    if len(text) > MAX_TEXT:
        raise CaptionError("The transcript is too long. Paste a shorter excerpt instead.")
    return text, cues
