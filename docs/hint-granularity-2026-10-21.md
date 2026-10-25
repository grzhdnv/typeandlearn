# Minimal meaningful hints — 21 October 2026

The reported second sentence had five phrase/line-level hint groups covering
24 source words. The previous validator accepted it because coverage was complete.
The user clarified that the intended unit is the **smallest meaningful chunk**,
not a fixed one- or two-word count.

## Change

- One source word is the default. Short English paraphrases of one source word
  remain valid. Idioms, separable verbs and grammatical constructions may contain
  more words when splitting would misrepresent their meaning. Surrounding subjects,
  modifiers and complements must remain separate.
- Multiword output now carries a `kind` and a nonempty `reason` naming the
  construction and explaining minimality. Missing justification enters the existing
  bounded, accounted repair/fallback flow. Reasons are retained in saved/cache JSON;
  old saved hint arrays remain readable with defaults for the additive fields.
- Cached output is checked for coverage and chunk metadata before reuse; invalid
  entries become misses without deleting saved learning data. New default prompt
  version is `v4-minimal-hints`; explicit older versions cannot bypass validation.
- These checks establish structure and justification, **not independent proof of
  linguistic minimality**. Semantic review remains part of the quality backlog.

## Saved-item repair

Only the affected sentence's hint JSON was replaced locally, using 24 contextual
word glosses. A private rollback copy was saved in `/private/tmp/` with restricted
permissions. Source, full sentence translation, sentence IDs, status and completion
were verified unchanged. API readback confirms 24 single-word hints and preserved
12-sentence completion. No provider request or regeneration was made.

All original sentences and five generated drills were checked for group sizes.
The sole other combined source hint is a legitimate reflexive-verb construction;
it was preserved. All generated drill hints were already individual source words.
No learning text, private hint JSON or rollback copy is included in this repository.

## Validation

- Full isolated checks passed: **145 backend / 35 frontend tests**, Ruff, Pyright,
  compilation, frontend types and production build.
- **46 Chromium tests passed** on the final full run, including longer idiom,
  separable verb, occurrence matching, IME and privacy regressions.
- Backend regressions reject unjustified clauses/pairs, accept a justified
  three-word idiom and noncontiguous separable verb, allow multiword English glosses,
  reject bad cached groups and exercise the real SDK's accounted repair path.
- The first full browser run had one unrelated mobile-width assertion failure;
  the unchanged complete suite passed on rerun. No layout code was changed.
- Existing SQLite unclosed-connection ResourceWarnings remain separate. No SQL
  schema or provider routing/budget changes; no new live-model acceptance claim.
