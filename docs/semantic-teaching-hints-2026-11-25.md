# Semantic teaching hints — 25 November 2026

## Problem and resulting behavior

The German regression cases illustrate several alignment errors.
Azure linked schönen to both very/good, left guten and willkommen unlinked, sliced
contractions into m glad / 're listening, and assigned you to dass. Local parser chunks
also produced inconsistent teaching units. Structurally valid provider offsets are not
semantic teaching annotations; earlier automated checks did not establish linguistic quality.

Azure continues to translate/cache complete sentences. Its raw links, coverage and parser
review evidence remain recorded, but are no longer published as learning hints. Existing
known idiom translation review remains intact. Separate optional hint jobs use the configured
LLM on the saved source and full translation, without repeating NMT. This applies to original
and generated practice, in both durable and legacy processing paths. Budget/governor/lease,
pause/resume, priority and scoped retry behavior are retained. New imports therefore use
additional LLM requests for hints; existing provider limits are unchanged and can defer work.

The teaching policy defaults to independently meaningful words; reflexive/separable verbs,
greetings, idioms and contractions can share a complete meaning. Glosses can expand a
contraction or restore an omitted conjunction rather than mechanically copying a substring
of a natural translation. Structural validation rejects contraction fragments, dropped source
members in claimed links, and different source mappings within one English word/contraction.
Correct uppercase A is accepted as an indefinite article.

A model can explicitly abstain on unclear source wording, using source_issue with no gloss
or links. The source occurrences remain covered but unavailable; the page explains the issue
and keeps translations/practice usable. For the reported stray an before a name, this prevents
teaching that an means Marlin. Source and names are not silently corrected.

Known automatic de-alignment results can be explicitly rebuilt even when they already contain
structured links. The UI offers Improve learning hints for aligned old evidence and retains
Retry hints for partial/failed work. Full snapshot comparison protects source, language,
translation, hints and metadata; manual/unknown legacy annotations remain protected. Pending
job promotion updates a rebuild snapshot without creating a duplicate job. Semantic hints retain
raw translation evidence and use semantic-hints-v1 provenance. No schema migration.
