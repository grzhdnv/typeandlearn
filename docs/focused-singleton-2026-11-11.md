# Focused singleton requests — 11 November 2026

## Request changes

Original-text context now consists of only the immediate previous/following sentence,
labelled as reference, with at most 1000 characters total. Target text stays separate
and complete. The beginning/middle/end document sample is no longer used for normal
singleton translation requests. At source boundaries only the available neighbor
is included; an isolated sentence has no context. Sentence identities/paragraphs,
progress and saved annotations remain unchanged.

The annotation prompt is 1063 characters instead of 1778. It explicitly translates
ONLY the sentence field, treats context as reference, retains exact occurrence
coverage and concise idiom hints, and clarifies source-position English markers.
Generation validation now rejects marked hints whose positions do not exactly cover
that hint group's source words, permitting normal bounded format repair. Unmarked
legacy hints retain existing compatibility behavior; saved hints are not rewritten.

TRANSLATION_CONCURRENCY defaults to 3 (configurable 1–15) and is wired through app
state into original processing. This lowers pressure without changing provider RPM,
daily/token/spend limits or local-minute admission queueing. One sentence per request
remains authoritative; batching stays disabled. Prompt version is v14-focused-sentence
in the example configuration. Singleton caches add
:focused-context-v1 and use neighboring context, isolating previous prompt/context
results. Existing saved learning content is preserved.

## Verification

Full checks: **362 backend / 49 frontend**, Ruff/Pyright/compilation/typecheck/build;
**12 focused Chromium cases** pass. Tests cover neighbor selection, bounded context,
unchanged target, repeated-target context differences, cache policy/provenance,
actual maximum concurrency three, and valid/missing/out-of-range English markers.
Existing resource/color warnings and Pyright update notice remain separate.

Three entirely invented non-sensitive German examples (short, pronoun/separable verb,
and longer subordinate clause) were run with the new prompt/context at concurrency
three. All produced coherent translations and structurally valid source coverage on
the first call in 2.96s / 3.75s / 8.60s. Manual inspection found highlight-position
errors in two cases, prompting the new generation guard and clarified examples.
The 34-word longer example was then retested with the guard: accepted on its first
call in 27.25s, 24 hint groups, no whole-sentence grouping. This is an initial small
synthetic result, not proven reliability or expert acceptance of the full article.
