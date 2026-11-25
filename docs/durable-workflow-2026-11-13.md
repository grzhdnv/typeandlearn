# Durable import work — 13 November 2026

The second stage of the import reliability work
is implemented using the existing database queue and worker. Granular highlighting,
linguistic acceptance and production-path simplification remain later work.

## Operations and saved results

New imports queue preparation, then independently runnable original-sentence translations,
exercise drafting, individual exercise translations, final exercise publication, optional
metadata and dictionary work. Hints remain per-sentence jobs. Stable work keys include the
input generation, operation and sentence/draft identity. Each job also has an immutable
random identity, so provider receipts cannot alias a later job if numeric IDs are reused.

Preparation publishes source sentences before optional enrichment. Local title/byline
recognition remains available without AI. Metadata needed to resolve an ambiguous source
header/language remains a preparation dependency; other metadata runs independently.
Readiness and parent state are projected from saved results/work, including after a crash
between result storage and parent-summary refresh. A blocked original does not discard
usable siblings or prevent optional exercises from completing.

Originals and exercises share translation/cache handling. Drafts are saved before any
exercise translation, each completed translation has its own checkpoint, and publication
replaces the old exercise set only when every new result is saved. Publication itself is
idempotent, preserving manual corrections made after a completed publication. Exercise
context selection and learned-word exclusions are shared with the retained legacy adapter.

Current-practice translation/hint requests precede ordinary originals; background hints
follow source work and precede optional work. Provider requests remain single-sentence;
no experimental transport batching is introduced. The current worker executes one queue
item at a time, and claims serialize work within each text; parallel per-text throughput
optimization is deferred.

Existing saved libraries are not rewritten or automatically reprocessed. An explicit retry
adopts an older import into the durable queue, retaining source sentences, completed
translations, typing progress and saved exercise checkpoints. Already queued legacy
`process_text` jobs retain their compatibility handler. Legacy adapter regression tests
select that path explicitly; production acceptance and browser tests exercise the new path.

## Waiting, review and replay

- `retry_at` releases the lease until a persisted timestamp. Normal provider cooldowns
  do not consume the bounded transient-error retry budget or sleep inside a running task.
- `waiting_for_budget` uses a known reset time when supplied; otherwise it needs explicit
  resumption after allowance/configuration changes. Oversized requests are blocked instead
  of repeatedly consuming retries or silently shortening the source.
- `blocked_configuration` and `needs_review` do not auto-retry unchanged input. Saved
  practice remains usable. Only transient failures consume the bounded retry allowance.
- `unknown_outcome` stops automatic replay. Provider receipts are associated with work;
  both ambiguous requests and earlier successful attempts lacking a usable checkpoint
  require review before another dispatch. Raw Azure/LLM cache hits replay without a new
  provider call. Cached Azure results remain replayable without credentials or a current
  request allowance. Ambiguous transport failure does not silently trigger fallback.
- Practice offers pause/resume and per-step retries. Pause prevents further queued work;
  an already dispatched request may finish. Failure or lease expiry while paused does
  not restart that work. Resume preserves cooldown deadlines and blocked/review states.
- Uncertain replay requires an explicit acknowledgement of possible duplicate billing.
  It authorizes only receipts associated with that work/request and owner. Conservative
  token, character and cost records are retained; authorization does not erase usage.
  The app does not claim exactly-once provider execution after an ambiguous network failure.

## Transaction boundaries

Every worker learning-data mutation validates the current job owner, immutable identity,
lease status and expiry inside the same transaction as the mutation, and checks expiry
again before commit. SQLite uses a write transaction; PostgreSQL uses text advisory locks
and row locks in a consistent order. Publication also compares input revision and/or the
expected saved source, translation and annotations. Deletion, language rebuilding and
vocabulary regeneration cannot let stale workers recreate or overwrite current learning
content. Dictionary executor threads propagate the work context.

Provider accounting and raw response/cache receipts deliberately outlive learning-data
leases: a lost worker must not erase a charge or known provider evidence. Job completion
can be replayed separately from a saved result without retranslating it. Language/target
changes remain blocked while a worker is active; pending superseded work is not resumed.

## Validation

- 451 backend tests passed; the ordinary run skips 21 opt-in PostgreSQL cases.
- All 21 PostgreSQL cases passed on a disposable local PostgreSQL 18 cluster: the same
  20 production-workflow acceptance scenarios plus populated migration/rollback retention.
  Native testing also caught and fixed a pre-existing PostgreSQL-only claim expression.
- 52 frontend unit tests and all 80 Chromium scenarios passed; Ruff, Pyright, Python
  compilation, frontend types, production build and diff checks passed.
- Recovery acceptance includes late original/exercise failure, long multi-paragraph source
  with quotes/repetition/emoji, restart, cooldown, budget/configuration blocks, review,
  uncertain replay acknowledgement, pause during request failure, lease expiry before
  mutation and immediately before commit, deletion, publication replay after manual edits,
  legacy checkpoint adoption and current-sentence priority without duplicate work.
- Real SDK adapters with synthetic HTTP transport verify provider/work association,
  saved generation through the queue and a timeout producing exactly one dispatch before
  entering unknown-outcome review. Browser tests cover typing preservation, actual API
  pause/resume, acknowledgement cancellation/acceptance and scheduled waits on a phone.
- No live inference or paid provider calls were made. Infrastructure checks do not establish
  translation/pedagogical quality. Existing SQLite ResourceWarnings, Node color warnings
  and the Pyright update notice remain separate; no unrelated cleanup or tool update.

## Activation and remaining scope

Migration `0013_durable_work` adds work identity, key, retry timestamp and error-code fields,
plus provider/work association and indexes. Additive fields and receipts are retained on
compatibility downgrade. Populated upgrade/rollback is tested on SQLite and PostgreSQL.
