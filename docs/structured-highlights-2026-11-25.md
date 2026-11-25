# Structured word highlighting — 25 November 2026

Structured links preserve existing source text, translations, progress and manual annotations.

## Stored contract and presentation

`HintGroup.alignment` is optional JSON alongside the existing words, hint and global
zero-based `source_indices`. Version `hint-links-v1` declares Unicode-code-point offsets
into the **exact saved hint string**, using half-open target ranges. Source indices refer
to occurrences in the full source sentence, including repeated spellings. They are not
local group positions. Existing sentence-level metadata retains raw provider projection,
coverage and derivation provenance independently.

Two modes are explicit:

- `links`: each entry maps one or more global source IDs to one or more English ranges.
  Shared IDs/ranges form many-to-many translation units. Unlinked source occurrences or
  English material remain gaps; they are not filled with invented word matches.
- `unit`: the whole source group and gloss represent one inseparable meaning. This keeps
  idioms and suitable grouped meanings intact instead of claiming a word-for-word match.

For `Der große Hund` / `The big dog`, source occurrence 1 can address `[4,7)` (big), while
occurrences 0 and 2 address their own spans. The full phrase remains visible as context.
The renderer expands a range touching part of a grapheme to the whole grapheme, preserving
combining accents and emoji sequences. It never normalizes the saved English string before
using its offsets. Invalid explicit IDs or malformed links fail closed, without guessed
spelling matches or a false English highlight. Hint text is rendered as text, never HTML.

Hint availability and raw sentence alignment evidence retain their existing meanings;
word-link gaps are explicitly shown in the contextual hint display. They do not invalidate
a saved translation or claim that the full sentence has passed linguistic review.

## Producers

Azure still translates/caches full sentences first. Local derivation projects recorded
source/target links into the existing displayed gloss, including discontinuous target
pieces. Partial target-word links broaden only to the touched English word; raw coverage
is preserved separately. Existing separable-verb grammar units bind the verb and particle
without confusing an identical preposition. Existing recognized idioms remain whole units.
The chunk derivation version is `de-alignment-v3`; the raw NMT cache version is unchanged.
Astral Azure source/target offsets still use the explicit unavailable-alignment fallback.

New LLM hints use a typed `LinkedGroupHints` protocol. English segments concatenate to the
exact plain gloss; the application computes offsets locally. A segment may address shared
source IDs or no reliable source ID. Models do not count character offsets or emit display
markers. Structural errors get the existing bounded repair; optional hint failure does not
discard translation. The original group protocol remains available for compatibility.
No provider selection, pricing policy, batching or live inference experiment changed.

## Existing hints and corrections

- Old plain grouped hints retain whole-unit behavior; old numbered marker strings retain
  their local numbering, alternatives and source-prefix display. Global occurrence IDs
  remain distinct from those local marker positions.
- Known automatic Azure results lacking structured links offer **Update word highlights**.
  Refresh snapshots compare the complete old source/translation/hints/metadata before
  publication. Recorded raw responses can be re-derived with no new translation request.
  Cache absence follows the existing explicit enrichment path. There is no bulk refresh.
- Manual and unknown-provenance legacy hints are preserved. All annotation saves now mark
  manual provenance, including older rows that had no automatic metadata.
- Changing a gloss invalidates its old structured links. Changing the full translation
  invalidates automatic links for its glosses. An unchanged save retains exact link data.
  Manual marker corrections remain supported. Source grouping is still server-owned.

No database migration is needed: alignment lives in existing hint JSON. The local schema
remains `0013_durable_work`. No automatic historical evidence backfill was performed.

## Validation

- 465 backend tests passed; the normal run separately skips 25 opt-in PostgreSQL cases.
- All 25 native PostgreSQL cases passed, including stored JSON links, stale refresh rejection,
  manual edits and the prior recovery/migration scenarios. The disposable cluster is stopped.
- 61 frontend unit tests and all 85 Chromium scenarios passed, plus Ruff, Pyright, Python
  compilation, frontend type checks/build and diff checks. Existing warnings remain separate.
- New regressions cover many-to-many/reordered/discontinuous links, repeated spellings,
  particle/preposition identity, whole idioms, explicit gaps, malformed ranges/IDs, astral
  English text, decomposed accents, source-prefix compatibility, reloads and edit invalidation.
- A real worker/HTTP/cache scenario upgrades an older Azure hint from cached evidence while
  preserving source, exact gloss strings, translation and typing progress, with one total
  synthetic provider request across initial translation and refresh.
- Browser checks exercise cursor movement, saved-data reload, missing-link messaging and
  phone layout. The rendered phone view was visually inspected.

The tests use synthetic or recorded responses. They establish contract/recovery/display
behavior, not semantic or pedagogical acceptance of model/provider alignments.

## Next

Review real passages in practice, using Option for contextual highlighting and Option+Command
for full translation. Record incorrect translations, overly broad groups, false word links
and missing links separately. Address evidenced quality problems, then consolidate retained
legacy/experimental processing paths after parity. The earlier audit is not fully complete
until human quality acceptance and path simplification are done.
