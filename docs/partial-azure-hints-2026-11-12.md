# Preserve useful hints when alignment is partial

## Cause

Azure returned useful word links for almost every phrase, but none for source `das` or
`gleich`. `make_hints` treated any unaligned source group as a reason to discard every
phrase hint and replace them with the full sentence.

## Change

Preserve linked groups and their exact source positions. An unlinked group has
`available=false`, an empty hint, and explicit source IDs. This is absence metadata, not
an invented English meaning. Source occurrence coverage remains exact. Default strict
LLM validation still rejects unavailable hints; only the local partial-alignment path
permits them. Existing payloads omit the new default-true field.

The API reports partial/unavailable hint status. Practice retains usable phrase hints and
displays no reliable hint at an unlinked word; the full translation remains accessible
through its existing shortcut. An editor may leave existing unavailable hints untouched
(null in the patch payload) or fill one manually. It cannot clear a previously available
hint. Filling a gap restores that group's availability without changing source positions.

Missing/malformed alignment no longer produces a misleading whole-sentence word hint:
source groups are explicitly unavailable. Unmapped leading/trailing English words do not
wipe out the other groups. Internal English gaps retain the existing broader-phrase rule.
Added grammatical grouping for modal + infinitive and complex preposition `rund um`.

The reported second sentence now has **12 groups: 10 available, two unavailable**.
Examples: `wissen sollt` -> `should know`; `rund um den KI-Chip-Hersteller Nvidia` ->
`surrounding the AI chip manufacturer Nvidia`; `das` and `gleich` remain unavailable.
This is not a claim that Azure preserved every source nuance: the unlinked temporal
`gleich` still warrants translation-quality review. No gloss was guessed or generated.
