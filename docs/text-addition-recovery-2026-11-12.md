# Text-addition recovery — 12 November 2026

The four findings from the text-addition review are addressed. This follows the
[alignment/readiness work](alignment-readiness-2026-11-12.md).

## Behavior

- The Add Text form reuses a submission ID for retries of the same draft. The database
  serializes concurrent saves within an owner account and returns the existing text/job.
  Reusing an ID for different content fails. A new submission can intentionally save
  the same source again. The form identity lasts for the mounted draft; this does not
  add draft persistence across browser reloads.
- Correcting a prepared text's language requires explicit confirmation. A single
  transaction clears derived sentences, exercises and text vocabulary, resets typing
  progress, and queues preparation under the corrected language. The source remains.
  Account-language dictionary entries and learned words remain independent. Active
  workers block language changes, including before sentence preparation completes.
- Exercise generation saves the drafted set before translation and checkpoints each
  completed translation. Retrying resumes the saved set rather than drafting another.
  Previously published exercises remain available until a complete replacement is ready.
  Explicit vocabulary regeneration clears the old draft checkpoint for its new targets.
- Partial/unavailable automatic hints can be retried explicitly. Saved hints remain
  usable while work is queued. Expected source, translation, language, hints and metadata
  fence rebuilds against intervening edits. Manual annotations are protected. Azure hint
  recovery must match the saved translation; mismatches require review.

## Storage and verification

Migration `0012_submission_identity` adds nullable submission ID/hash columns and a
unique owner/submission index. Historical rows retain null identities. Downgrading
retains identities so rollback/re-upgrade cannot silently remove duplicate protection.

427 isolated backend tests, 52 frontend unit tests and all 76 Chromium tests pass;
Ruff, Pyright, Python compilation, frontend type checks and production build pass.
Regressions cover concurrent/repeated submissions, payload conflicts, account isolation,
confirmed rebuilding, active workers before/after preparation, persisted exercise recovery,
manual/stale hint edit protection, and populated migration/rollback preservation.
The previous logs-page navigation timeout passed in both its six-test rerun and the full suite.
Existing SQLite ResourceWarnings and Node color warnings remain separate.
Tests use disposable databases and synthetic provider responses; no live inference.

## Limits and next work

The [phase-two follow-up](durable-workflow-2026-11-13.md) now implements per-sentence/stage
work, classified wait/review states, pause/resume, replay acknowledgement and transactional
fencing, with native PostgreSQL acceptance. Structured granular highlighting and linguistic
acceptance remain open. The earlier SQLite-only limitation is historical.
