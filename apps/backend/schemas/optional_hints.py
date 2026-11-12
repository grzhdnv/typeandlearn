"""Independent translation and whole-group hint outputs."""
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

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
