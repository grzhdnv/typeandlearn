# Request pacing for long imports

A 113-sentence import exposed a mismatch between the 15-concurrent-translation
pipeline and its local 20-request-per-minute OpenRouter allowance. After the first
burst, waiting requests hit the ten-second admission deadline and produced local
429 logs with no provider call ID. These were normal local capacity waits.

## Current behavior

The atomic shared provider governor labels local OpenRouter minute-limit exhaustion
separately from provider cooldown and daily allowance exhaustion. It calculates the
oldest reservation's remaining rolling-window lifetime plus a small boundary margin.
The transport queues those requests until admission succeeds, rechecking at most
once a second without holding database locks while asleep. Local minute waits do
not consume the bounded provider-cooldown waiting allowance.

The existing 15-request concurrency bound remains. Every admitted request still
requires a real reservation, including repair calls; all processes/accounts share
the governor. Rate, daily, token and spending caps are unchanged. A waiting request
retains a single in-progress audit entry rather than becoming repeated local 429
attempts. Once admitted it is sent once through normal transport/accounting.
The app keeps its waiting_for_capacity status and the worker keeps heartbeating.

Worker-scoped active checks run on each admission pass, verifying job ownership
and text existence. Deleting a text or losing its lease stops the wait before a
new inference request is admitted; asyncio cancellation also clears waiting status.
The worker context is restored after processing exits.

OPENROUTER_MAX_WAIT_SECONDS continues to bound upstream cooldown/daily-allowance
waits; it no longer turns an ordinary local OpenRouter minute reset into an error.
Actual provider 429s, daily limits, application token budgets and paid-spend caps
retain their prior behavior. Groq's configured short-wait fallback behavior remains.
No new configuration, schema, dependency or ignored host-setting change is required.

This is capacity admission, not an offline/sleep pause control. Connection failures,
provider outages and graceful shutdown draining are separate concerns. Existing
saved content is untouched and the deleted import was not restored or restarted.

## Verification

A synthetic workload uses the real SQLite governor, governed HTTP transport and
request log repository: 113 requests, concurrency 15, limit 20 RPM, virtual time
across multiple minute windows. All 113 finish with HTTP 200, no local 429 logs,
no quota bypass and no paid call. Individual reservation timestamps are checked
against every rolling window. HTTP provider/catalog responses are local fixtures.

A real-SDK translation test configures a paid fallback and a zero bounded wait:
ordinary local minute waits still complete on free OpenRouter with no fallback.
Separate tests check daily/app-token limits, actual upstream cooldown, exact shared
reset delay, cancelled waits and deleted/reassigned jobs. API fixtures verify the
actual worker active-check context detects text deletion and is restored afterward.
Existing browser cases cover truthful waiting status, import and practice/reload.
Full validation: 338 backend / 49 frontend checks and 12 focused Chromium cases.
No live inference was needed or started.
