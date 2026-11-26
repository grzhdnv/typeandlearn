"""Independent translation and whole-group hint outputs."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

class PlainTranslation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation: str = Field(min_length=1, description="The complete natural English translation of the target sentence.")

    @field_validator("translation")
    @classmethod
    def meaningful_text(cls, value: str) -> str:
        return validate_english_text(value)

class GroupHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    word_indices: list[StrictInt] = Field(min_length=1)
    hint: str = Field(min_length=1, description="A contextual English meaning for this whole source group.")

    @field_validator("hint")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Provide a nonempty contextual English meaning")
        return value

class GroupHints(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation_hints: list[GroupHint] = Field(min_length=1)


class EnglishHintSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    word_indices: list[StrictInt]


class LinkedGroupHint(GroupHint):
    grammar_note: str | None = Field(default=None, max_length=180,
        description="Optional short learner-facing explanation of the SOURCE grammar; omit when unnecessary or uncertain.")

    @field_validator("grammar_note")
    @classmethod
    def clean_grammar_note(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    hint: str = Field(description="A contextual gloss; empty only when source_issue explains unclear source wording.")
    source_issue: str | None = Field(default=None, description="Brief source wording problem; isolate only the unclear occurrences, never guess a repaired source.")

    @field_validator("hint")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def check_source_issue(self):
        if self.source_issue is not None:
            self.source_issue = self.source_issue.strip()
            if not self.source_issue or self.hint or self.english_spans or self.mode != "unit" or self.grammar_note:
                raise ValueError("Unclear source uses a nonempty source_issue, empty gloss/spans and unit mode")
        elif not self.hint:
            raise ValueError("A clear source group requires a contextual gloss")
        return self

    mode: Literal["links", "unit"]
    english_spans: list[EnglishHintSpan]


class LinkedGroupHints(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation_hints: list[LinkedGroupHint] = Field(min_length=1)


def validate_english_text(value: str) -> str:
    """Reject obvious corrupt output; this is not a semantic-quality verdict."""
    value = value.strip()
    if not value or not any("a" <= c.lower() <= "z" or c.isdigit() for c in value):
        raise ValueError("Return English text, not whitespace or non-English symbols")
    return value


def validate_translation_text(source: str, translation: str) -> str:
    from services.hint_validation import source_tokens
    translation = validate_english_text(translation)
    letters = [c for c in translation if c.isalpha()]
    if len(source_tokens(source)) > 1 and len(letters) == 1:
        raise ValueError("Translate the complete sentence; a single character is not a sentence translation")
    return translation
