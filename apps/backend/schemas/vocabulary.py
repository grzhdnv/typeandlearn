"""Account vocabulary browsing and explicit dictionary lookup contracts."""

from typing import Literal
from pydantic import BaseModel, Field


class VocabularyText(BaseModel):
    id: int
    title: str
    language: str


class VocabularyWord(BaseModel):
    word: str
    translation: str | None = None
    count: int
    language_count: int
    text_count: int
    learned: bool = False
    word_kinds: list[str] = []


class VocabularyPage(BaseModel):
    language: str
    languages: list[str]
    texts: list[VocabularyText]
    text_id: int | None = None
    words: list[VocabularyWord]
    total: int
    occurrences: int
    offset: int
    limit: int
    incomplete_texts: int = 0


class VocabularySource(BaseModel):
    text_id: int
    title: str
    count: int


class VocabularyDetail(BaseModel):
    word: str
    language: str
    translation: str | None = None
    sources: list[VocabularySource]
    message: str | None = None
    learned: bool = False
    forms: list[dict] = []


class VocabularyLookup(BaseModel):
    language: str = Field(min_length=1, max_length=40)
    word: str = Field(min_length=1, max_length=200)


VocabularySort = Literal["frequency", "alphabetical"]


class VocabularyLearningUpdate(VocabularyLookup):
    learned: bool = Field(strict=True)


VocabularyKind = Literal["all", "content", "function", "other", "unclassified"]
LearningStatus = Literal["all", "learning", "learned"]
