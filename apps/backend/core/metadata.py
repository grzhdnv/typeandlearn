"""Canonical handling of absent descriptive metadata from users and providers."""

import re
from typing import Annotated

from pydantic import BeforeValidator


def normalize_optional_metadata(value: str | None) -> str | None:
    """Treat only empty values and serialized null sentinels as absent."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Metadata must be text or null")
    value = value.strip()
    return None if value.casefold() in {"", "null", "none", "undefined"} else value


OptionalMetadata = Annotated[str | None, BeforeValidator(normalize_optional_metadata)]


def normalize_category(value: str | None) -> str | None:
    """Use one broad Poetry shelf for poetic forms, including legacy labels."""
    value = normalize_optional_metadata(value)
    if value is None:
        return None
    words = set(re.findall(r"[a-z]+", value.casefold()))
    if words & {"poetry", "poem", "poems", "ode", "odes", "sonnet", "sonnets", "haiku", "elegy", "elegies", "ballad", "ballads", "lyric", "lyrics"}:
        return "Poetry"
    return value


CategoryMetadata = Annotated[str | None, BeforeValidator(normalize_category)]
