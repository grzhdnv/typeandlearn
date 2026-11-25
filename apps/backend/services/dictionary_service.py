"""Service for fetching dictionary translations."""

import logging
from typing import Optional
from dataclasses import dataclass, field
from html.parser import HTMLParser

import requests

logger = logging.getLogger(__name__)

class MLStripper(HTMLParser):
    """Simple HTML stripper using built-in html.parser."""
    def __init__(self) -> None:
        super().__init__()
        self.reset()
        self.strict = False
        self.convert_charrefs = True
        self.text: list[str] = []

    def handle_data(self, data: str) -> None:
        self.text.append(data)

    def get_data(self) -> str:
        return ''.join(self.text)

def strip_tags(html: str) -> str:
    """Remove HTML tags from a string."""
    s = MLStripper()
    s.feed(html)
    return s.get_data().strip()

class DictionaryLookupUnavailable(RuntimeError):
    """The dictionary request failed; absence of an entry is a separate normal result."""


@dataclass
class DictionaryOutcome:
    missing: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "failed" if self.failed else "partial" if self.missing else "ready"

    @property
    def message(self) -> str | None:
        if self.failed:
            return "The dictionary service is temporarily unavailable for some words. Saved text and translations remain usable."
        if self.missing:
            return "No dictionary entry found for: " + ", ".join(sorted(self.missing)) + "."
        return None


class DictionaryService:
    """Fetch word definitions from Wiktionary."""

    def __init__(self) -> None:
        """Initialize the Dictionary Service."""
        self.base_url = "https://en.wiktionary.org/api/rest_v1/page/definition"

    def translate_word(self, word: str, source_language: str, target_language: str = "english") -> Optional[str]:
        """
        Fetch definitions for a single word using the Wiktionary REST API.
        
        Args:
            word: The word to translate.
            source_language: The source language name (e.g., "german", "spanish").
            target_language: Unused for Wiktionary since we hit the English wiktionary.
            
        Returns:
            Definitions grouped by part of speech, or None for no matching entry.
            Service/transport failures raise DictionaryLookupUnavailable.
        """
        lang_map = {
            "english": "en",
            "german": "de",
            "spanish": "es",
            "french": "fr",
            "italian": "it",
            "portuguese": "pt",
            "dutch": "nl",
            "russian": "ru"
        }
        
        source_code = lang_map.get(source_language.lower(), source_language[:2].lower())
        
        # Try fetching exact word, fallback to capitalized if not found (for German nouns)
        words_to_try = list(dict.fromkeys([word, word.capitalize(), word.lower()]))
        
        headers = {
            "User-Agent": "TypeAndLearnApp/1.0 (https://github.com/mgrzhdnv/typeandlearn; hello@typeandlearn.com)"
        }
        
        import urllib.parse
        for w in words_to_try:
            url = f"{self.base_url}/{urllib.parse.quote(w, safe='')}"
            try:
                response = requests.get(url, headers=headers, timeout=5.0)
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise ValueError("Unexpected dictionary response")
                entries = data.get(source_code, [])
                if not isinstance(entries, list):
                    raise ValueError("Unexpected dictionary entries")
                lines = []
                for entry in entries:
                    definitions = [strip_tags(d.get("definition", "")) for d in entry.get("definitions", [])]
                    definitions = [definition for definition in definitions if definition]
                    if definitions:
                        lines.append(f"[{entry.get('partOfSpeech', 'Definition')}]")
                        lines.extend(f"  {i}. {definition}" for i, definition in enumerate(definitions, 1))
                if lines:
                    return "\n".join(lines)
            except Exception as error:
                logger.warning("Dictionary request unavailable (%s)", type(error).__name__)
                raise DictionaryLookupUnavailable("Dictionary lookup is temporarily unavailable") from error
        return None
