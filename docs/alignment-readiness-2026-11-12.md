# Alignment evidence and independent readiness — 12 November 2026

This stage separates translation readiness from optional annotations.
Infrastructure checks do not establish translation or pedagogical quality.

## Behavior

- Azure validates and caches the full translation/raw projection before optional parsing.
  Parser/model/derivation errors produce explicit unavailable hints with a bounded reason;
  they no longer discard valid translations. Suspected literal idiom translations still
  require review and are not saved as usable content. Lease loss still propagates.
- Astral characters in either source or target preserve the exact text and translation.
  Alignment is unavailable with `unsupported_unicode_offsets`. No provider ranges are
  interpreted, truncated, converted or passed to browser highlighting in this case.
- New original and generated rows retain `alignment_metadata`: mode, raw projection,
  derivation version, source/target coverage, offset convention and review reason.
  The API retains partial/unavailable modes even when all displayed source groups have
  glosses; a missing leading English word cannot become `hint_status=ready` on readback.
- Coverage measures the fraction of **alphanumeric Python code points** touched by raw
  provider links. Inclusive Azure ranges are converted to half-open Python ranges only
  for BMP source AND target. Coverage is structural evidence, not semantic acceptance;
  local phrase broadening can yield usable hints despite incomplete raw links.
- Source/translation/hint readiness is derived independently from saved original rows.
  Exercises and dictionary outcomes have their own persisted status and safe error.
  An optional failure completes the parent process job with usable originals preserved;
  Practice displays the optional issue and offers the existing exercise retry operation.
  Dictionary repair updates its own outcome without retranslation or new process jobs.
- Retrying exercises skips processed originals and retains previous exercises if the
  replacement fails. The known unknown-Azure-outcome replay block remains intact.
  A second cache check after admission closes a concurrent cache-miss race; only a
  provably undispatched reservation is cancelled (zero characters), never uncertain usage.
- Manual annotation edits replace automatic alignment metadata with `manual-v1`; old
  automatic coverage/projections are not presented as evidence for the edited content.
  Raw provider evidence remains in its existing cache/log lifecycle.

## Storage and compatibility

Migration `0011_alignment_readiness` adds nullable JSON columns `texts.optional_work`,
`sentences.alignment_metadata` and `practice_sentences.alignment_metadata`. It adopts
already-created test schemas and retains additive columns/evidence on downgrade.
No stored sources, translations, hints or typing progress are rewritten by migration.
Old rows retain legacy hint behavior and null alignment evidence; missing historical
exercise/dictionary outcomes are `unknown`, not invented successes. No bulk backfill.
LLM hints and old marker payloads retain compatibility; this phase adds no word links.

## Validation

- 420 isolated backend tests, 52 frontend unit tests, Ruff, Pyright, Python compilation,
  frontend type check/build, and nine targeted Chromium scenarios.
- New regressions cover the partial-to-ready bug after real worker save/readback,
  source/target emoji fallback and cache replay, parser failure, optional exercise and
  dictionary failure/recovery without retranslating originals, lease loss during exercises,
  manual metadata invalidation, and populated migration/rollback evidence preservation.
- Browser scenarios cover optional retry with typing preserved, late hints, partial gaps,
  exact source occurrences, annotation editing, dictionary repair and progress polling.
- Provider requests use recorded/synthetic MockTransport fixtures and disposable databases.
  No new live inference or linguistic acceptance run. Existing SQLite ResourceWarning
  and Node color warnings remain separate, with no unrelated cleanup.

## Remaining work

The [text-addition recovery](text-addition-recovery-2026-11-12.md) and
[durable-workflow follow-up](durable-workflow-2026-11-13.md) now implement persistent
exercise drafts/results, explicit hint retries, per-sentence/stage jobs, wait/review states
and transactional lease fencing. Structured granular highlighting and human linguistic
acceptance remain later work. Raw provider response caching still precedes optional local
derivation; this is not a claim of exactly-once provider execution.
