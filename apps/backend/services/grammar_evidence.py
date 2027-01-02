"""Bounded source grammar predictions for hint generation, never an authority."""
from functools import lru_cache
import logging

from services.german_chunks import GermanChunker
from services.spacy_cache import shared_spacy_cache

logger = logging.getLogger(__name__)

@lru_cache(maxsize=1)
def _chunker() -> GermanChunker:
    return GermanChunker(shared_spacy_cache)

def grammar_evidence(source: str, language: str) -> dict:
    if language.strip().lower() not in {"german", "de"}:
        return {"status": "unavailable", "reason": "no_local_language_model"}
    if len(source) > 1500:
        return {"status": "unavailable", "reason": "evidence_length_limit"}
    try:
        packet = _chunker().grammar_evidence(source)
        if len(packet["tokens"]) > 60:
            return {"status": "unavailable", "reason": "evidence_length_limit"}
        return packet
    except Exception as error:
        logger.info("Source grammar evidence unavailable (%s)", type(error).__name__)
        return {"status": "unavailable", "reason": "parser_unavailable"}
