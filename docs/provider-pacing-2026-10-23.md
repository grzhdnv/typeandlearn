> Later follow-up: Logs now polls request summaries every two seconds while visible,
> refreshes on return/focus, preserves expanded rows by ID and fetches completed
> responses. The earlier usage-only polling made requests appear stuck.
> Local `.env` and `.env.example` now use `GROQ_MAX_WAIT_SECONDS=2`, superseding
> the 120-second local wait described below. Known waits beyond that budget select
> Ultra immediately; quota accounting and paid caps are unchanged. The backend's
> no-env default remains 120 seconds. The already-running Chloë job retains its old
> settings until backend restart; it is deliberately left uninterrupted.
> Offline real-SDK coverage verifies full Groq minute capacity selects free Ultra
> without sleeping or dispatching Groq inference. This does not establish that
> Ultra has lower end-to-end latency; free-provider load and quality retries vary.

> Later follow-up on 23 October: the user disabled self-imposed local test caps.
> `DAILY_TOKEN_LIMIT=0` now disables the app token cap; no wait for 8 p.m. is needed
> for that allowance. Existing usage/unknowns and paid caps remain. Groq local pacing
> uses the supplied account allowances, and OpenRouter RPD 0 defers to upstream.
> Latest verification is 194 backend / 36 frontend / 48 Chromium. The capped live
> retry below remains historical evidence; no further live inference was run here.

# Provider pacing and real-text acceptance — 23 October 2026

## Changes

Groq remains primary. The account limits supplied in ADR-0005 include 8,000 TPM;
the old 6,400 setting reserved 20% headroom. The TPM default now uses 8,000 while
24 RPM, 800 RPD and 160,000 TPD remain unchanged. Actual provider remaining/reset
headers, shared reservations and upstream cooldowns still restrict dispatch.
No private `.env`, keys, paid caps or normal owner allowance were changed.

Short-term capacity contention waits up to 120 seconds per request instead of ten.
The rolling window computes the next sufficient expiry, with one-second rechecks
for usage reconciliation. A request larger than the entire minute capacity selects
fallback rather than waiting indefinitely. Unknown usage is never cleared.
The owner-scoped worker publishes `waiting_for_capacity`; the UI explains automatic
resumption and keeps original practice usable. The prior stage returns after the
last concurrent waiter leaves; status writes check the worker lease.

OpenRouter catalog/preflight rejection is now a typed provider-unavailable error.
It can select the next explicitly configured fallback, including the existing
capped DeepSeek provider. No inference is sent to an unavailable or paid OpenRouter
variant. Generic bad requests, credential failures and application/spend budgets
remain terminal. Safe messages identify unavailability and oversized requests.

The saved Groq HTTP 400 response had a missing closing array delimiter. Adding it
locally made the failed payload match the sent schema; no repaired content was
published. Subsequent live calls also returned `finish_reason=length` at the old
2,048-token ceiling. The existing single repair now explicitly requests closed
arrays/objects and never echoes the failed generation.

After that live run finished, annotation output budgeting was made length-aware:
translation/source analysis/review allow at least the base budget where the ceiling
permits, estimating 512 + 64 tokens per source-word occurrence or hint, up to
`LLM_ANNOTATION_MAX_OUTPUT_TOKENS=8192`. Short tasks retain the 2,048 base. All
input/output reservations must still fit provider and owner allowances; large
requests can select fallback before any Groq inference. This is a bounded estimate,
not a guarantee that every arbitrarily long annotation will fit.

## Live result before the length-aware budget change

One user-authorized retry of the imported German concert poem used the real app,
private learning database, real shared accounting and normal routing. No synthetic
free-test overrides, quota resets or owner rotation were used.

- Elapsed: 656.2 seconds, approximately 10 minutes 56 seconds.
- 41 logged attempts, including locally blocked/preflight attempts.
- 72,429 returned tokens; estimated returned-call cost $0.016758.
- Both stored original sentences now have translations and hints; no drills were
  published because complete-set generation stopped at the application allowance.
- Final refusal: 74,244 used + 22,550 reserved/unconfirmed tokens; a new 3,980-token
  reservation could not fit the normal 100,000 daily allowance. These values include
  earlier calls. The daily reset is 24 October 00:00 UTC (23 October 8 p.m. Eastern).
- Exact source hash and saved completion were unchanged. A private rollback snapshot
  is retained under `/private/tmp/typeandlearn-before-provider-retry-zsosdxhq/`.
- Groq successes, capacity waiting, unavailable-MiniMax skip and DeepSeek continuation
  were observed. The live Logs UI showed usage, source links and populated request/
  response details. Raw content remains in private app logs, outside Git.

This establishes the pacing/status/fallback path, not end-to-end learning acceptance.
The later length-aware output change has offline SDK serialization coverage but no
new live inference yet: the remaining daily allowance cannot fit the intended long
annotation probe. No further inference or scheduled retry was started.

## Verification

Final isolated `npm run check`: 191 backend / 36 frontend tests; Ruff, Pyright,
compilation, frontend types and production build pass. The Chromium suite passes
47/47 with one worker, including the capacity-wait practice flow. Browser testing
preceded the output-budget-only backend follow-up; the UI did not change afterward.
Existing SQLite unclosed-connection ResourceWarnings remain. PostgreSQL acceptance
was not rerun; no database schema or migration changed.

Regressions cover full 8,000-token use, exact rolling-window expiry, impossible
request admission, real SDK fallback past a missing free model, cancellation wait
cleanup, malformed-output repair, length-aware request serialization, concurrent
worker wait-state restoration and usable practice during waiting.

## Remaining work

After the daily reset, validate the final length-aware path without regenerating
completed originals unnecessarily. The real poem exposed substantial end-to-end
latency and token consumption in the existing review pipeline; fast transport alone
does not make full enrichment fast. The final v9 linguistic/CEFR acceptance remains
open; transport success is not a quality verdict.

Metadata detection recognized the title/author but did not remove their leading
lines from typing practice. Header removal needs a separate source-preserving fix.
Native macOS accent entry and protected staging remain open. The changes in this
follow-up are local, uncommitted and unpublished; unrelated `opencode.json` is untouched.
