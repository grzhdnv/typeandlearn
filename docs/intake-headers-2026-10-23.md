# Leading metadata in new text intake — 23 October 2026

## Result

New uploads use `leading-metadata-v1`. The complete submitted `source_text` is
immutable. A separate character offset in the existing intake checkpoint records
where the practice body begins. Title and author metadata remain visible while
recognized leading header lines are excluded from sentence preparation, vocabulary,
translation requests and generated-exercise source excerpts.

Recognition is conservative. Labeled titles/bylines, dated personal-name bylines
and known title/author pairs can be identified locally, including without provider
credentials. Labels support English, German, French, Italian and Spanish forms.
Dates are excluded from the author metadata value but preserved in the saved source.

Ambiguous short opening blocks wait for the existing metadata analysis/review before
practice rows are published. The metadata contract now returns optional exact
`header_lines`; the reviewer checks their role as front matter. Only complete,
leading source lines matching the identified title/author are eligible. A plain
inferred title matching the opening verse is insufficient by itself. Rewritten,
nonleading, invented, repeated or body-line claims are ignored. The body must remain
nonempty. Movement/stanza headings and mentions within the body stay in the text.
This is not a general content-deletion or arbitrary front-matter parser.

If ambiguous headers cannot be confirmed, preserve the opening text. Clear headers
can still be removed offline. Ordinary texts with explicit language retain their
existing early-practice behavior during optional metadata waits. Once preparation
publishes sentence rows, the boundary is frozen: retries, metadata edits and word
regeneration cannot shift sentence IDs, positions or completion.

The policy marker is added only to new uploads. Existing imports, including the
reported concert text, are not repaired, regenerated or resegmented by this change.
No schema migration is needed; the checkpoint uses existing intake-options JSON.

## Verification

- Final isolated checks: 208 backend / 36 frontend; lint, types, compilation and
  production build pass. Existing SQLite connection ResourceWarnings remain.
- Chromium: 49/49 pass, including an actual upload/worker/practice flow with blank
  provider keys. The title/author display remains, typing starts at the body and
  the API returns the unchanged submitted source.
- Tests cover Unicode, decomposed accents, CRLF/BOM, both byline orders, dates,
  labeled and metadata-confirmed title-only headers, retained opening verse,
  retained movement headings, body repetitions, invalid/nonleading claims,
  metadata-only input, offline intake, user edits during metadata waits, legacy
  imports, vocabulary/drill context, regeneration and progress preservation.
- A read-only boundary check on the six extracted concert files recognizes all five
  dated bylines locally. The Italian title-only case was checked with a simulated
  positive header claim; this was not a new live AI assessment.
- External LLM/dictionary calls are mocked in automated checks; real spaCy and
  repository/API/worker behavior are exercised. No live inference was launched.
  PostgreSQL integration was not rerun; no database schema changed.

The main app remains stopped, per the user request. Groq → Nemotron Ultra free →
capped DeepSeek routing and uncapped local testing are unchanged. This work remains
local, uncommitted and unpublished. Linguistic/CEFR acceptance is separate.
