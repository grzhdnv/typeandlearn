"""Web import previews and retained source evidence."""
from typing import Literal

from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class CaptionCue(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(max_length=10000)


class SourceImport(BaseModel):
    url: str = Field(max_length=2048)
    kind: Literal["article", "youtube"]
    title: str = Field(default="", max_length=1000)
    author: str = Field(default="", max_length=1000)
    language: str = Field(default="", max_length=100)
    caption_type: Literal["manual", "automatic"] | None = None
    original_text: str = Field(max_length=200000)
    cues: list[CaptionCue] = Field(default_factory=list, max_length=20000)

    @field_validator("url")
    @classmethod
    def https_source(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.port not in (None, 443):
            raise ValueError("Source links must be public HTTPS URLs")
        return value



class ImportPreviewRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    language: Literal["German", "French", "Italian", "Spanish", "English"] = "German"


class ImportPreview(BaseModel):
    text: str
    source: SourceImport
    warning: str = ""
