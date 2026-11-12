"""Small, target-adjacent reference context for singleton annotation requests."""
from collections.abc import Sequence

CACHE_SUFFIX = ":focused-context-v1"


def nearby_context(sentences: Sequence[str], index: int, limit: int = 1000) -> str:
    """At most the preceding/following sentence; never duplicate or clip the target."""
    if not 0 <= index < len(sentences):
        raise IndexError("Target sentence is outside the source")
    if limit < 40:
        raise ValueError("Context limit must allow reference labels")
    width = (limit - 32) // 2
    before = sentences[index - 1].strip() if index else ""
    after = sentences[index + 1].strip() if index + 1 < len(sentences) else ""
    if len(before) > width:
        before = "…" + before[-(width - 1):].split(" ", 1)[-1]
    if len(after) > width:
        after = after[:width - 1].rsplit(" ", 1)[0] + "…"
    return "\n".join(label + text for label, text in (("Before target: ", before), ("After target: ", after)) if text)
