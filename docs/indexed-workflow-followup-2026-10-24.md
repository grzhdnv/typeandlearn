# Indexed workflow follow-up — 24 October 2026

The concert benchmark exposed two different problems: structured-output failures
and incorrect language judgments. This follow-up replaces fragile copying/index
bookkeeping with local binding and tests the remaining semantic limitations.

## Implementation

- Translation generation emits integer occurrence IDs. The app reconstructs exact
  canonical source spellings, including contractions and repeated occurrences.
  Coverage, strict integer/range checks and minimal-group validation remain required.
  Stored/public hints retain their existing `words` shape; private positions are
  only used while reviewing a new candidate.
- Source analysis has required keys for every occurrence. Reviewer hint, multiword
  and source-relation assessments also have required keys. The app supplies their
  indices and linked hints, so an omitted audit cannot silently approve a candidate.
  Unsupported linked meanings require material hint issues, independently of the
  full translation. Review schema presents evidence before the final verdict.
- Hints request concise contextual English rather than technical grammar claims.
  Prompts clarify ordinary clauses/agreement are not grouping exceptions, elisions
  must remain attached to their original occurrence, real spelling must be checked,
  and valid ellipsis/pronouns/English adjective order must not be rejected.
- Candidate-blind source analysis is reused across one semantic revision; critics
  remain fresh. Schema repair omits the failed answer and its reasoning from the
  next request, retaining original input and concise validation feedback. Audit
  logs preserve the full initial response. The one-repair/one-revision bounds stay.
- Prompt version `v11-indexed-hints`, quality policy `semantic-review-v6-indexed`.
  Existing saved texts/progress are untouched. Groq low → Ultra free → capped
  DeepSeek routing and interactive two-second Groq wait remain unchanged.

## Validation method

Live development used a native-format Chloë probe, a four-case diagnostic batch,
a four-case required-audit batch, a compact-repair Chloë follow-up and two French
critic calibration cases. No personal text/job was regenerated. Tests used Groq
low without paid fallback. Diagnostic waits allow 65 seconds to keep the requested
model fixed; these are workflow tests, not interactive latency measurements.
Original provider limits and all earlier unknown reservations remain enforced.

Two concert excerpts were new at first inference: the opening semicolon segment
from *Das Veilchen* and Arianna’s inability to bear separation. Later repetitions
are regression retests, not new held-out samples. A separate untouched Tasso
passage was prepared for the final workflow. That run was stopped before Tasso
started when the user requested winding down.

A fresh user-requested Astra reviewer first prepared source-only references, then
received anonymous candidate packets without model identity, app status, timing,
generator rationales or earlier review labels. Findings are AI review evidence,
not human gold labels. Borderline language is kept separate from clear errors.

## Results at graceful shutdown

| Check | Result |
| --- | --- |
| Native Chloë generation probe | Valid indexed output, 20 groups, 2,051 tokens, 2.93 seconds; no semantic acceptance claim |
| Required-audit four-case batch | 3/4 completed: violet, Arianna separation, French restriction; Chloë blocked during a repair exceeding 8,000-token capacity |
| Blind Astra review of those candidates | Arianna/French pass; violet borderline nonblocking English; Chloë clear attachment/gaze error |
| Compact-repair Chloë follow-up | Encountered Groq’s rejection of transformed empty audit objects |
| Final empty-category schema smoke | Corrected zero checks to bounded empty arrays; live Groq review accepted it |
| French critic calibration, actual free fallback | Ultra rejected the wrong `ne → not` hints and accepted valid `ne … que → only` with English ellipsis; Astra agrees with both |
| Final normal-routing run | Chloë generation succeeded on Groq; stopped during Ultra source analysis. No final semantic review; Tasso never started |

Seven anonymous candidates received Astra verdicts: three passes, three clear
material defects (two Chloë variants plus the deliberately defective French
control), one borderline nonblocking result. This is not a new model ranking.
The app’s three accepted required-audit outputs had two passes and one borderline
judgment; the small, repeated sample does not establish general reliability.
**Chloë’s semantic failure remains unresolved.** Source analysis/review sometimes
misreads `Lieb’` as the beloved and misattaches the gaze; the final code has not yet
completed and independently passed that passage. No claim that all five original
critic misses or auxiliary/contraction errors are solved is justified.

Schema repair now avoids replaying invalid answers; the observed oversized retry
was 8,014 estimated tokens against a real 8,000 TPM limit. The compact repair has
SDK regression coverage. Empty-audit native compatibility additionally has a live
Groq smoke test. Required maps encode complete coverage, not sound interpretation.

## Verification and accounting

- Full project checks: **228 backend / 38 frontend**; Ruff, Pyright, compilation,
  frontend types and production build pass. Standalone evaluation script lint passes.
- Chromium: **52/52** in the final full run. An earlier full run had one mobile
  overflow failure (51/52); isolated rerun and fresh full run passed. No new mobile
  fix was made. Existing SQLite ResourceWarnings remain; no PostgreSQL rerun.
- **44 physical provider calls**, zero provider HTTP 429s, zero ledger cost and no
  paid fallback. Groq: 41 calls / 101,677 quota-accounted tokens. OpenRouter: three
  calls / 10,779 tokens, including **3,765 retained unknown tokens** for the cancelled
  source-analysis request. Combined: 108,691 reported + 3,765 held = 112,456.
- These totals include development diagnostics, the empty-schema smoke, two critic
  controls, and the interrupted run. Earlier benchmark reservations remain intact.
  One additional local evaluation-budget rejection was not a physical provider
  call; the last bounded cases used genuine shared limits plus normal free fallback.
  Do not reset counters or treat missing usage as zero.
- No evaluation runner remains. Development app remains running, `/healthz` HTTP
  200. The cancelled request log was finalized as unknown/CancelledError; its quota
  reservation remains unknown. No personal text, job or practice progress changed.
- Changes remain local/unpublished; no commit or push during this follow-up.

Durable evidence: [results](evaluations/indexed-workflow-2026-10-24.results.json),
[Astra](evaluations/indexed-workflow-2026-10-24.astra-review.json),
[accounting](evaluations/indexed-workflow-2026-10-24.accounting.json),
[anonymous packet](evaluations/indexed-workflow-2026-10-24.blind.json),
[final prompts](evaluations/indexed-workflow-2026-10-24.prompts.json),
[interrupted Chloë](evaluations/indexed-workflow-2026-10-24.interrupted.json),
[empty-schema smoke](evaluations/indexed-workflow-2026-10-24.empty-schema.json).
Raw transport evidence and temporary runners remain under
`/private/tmp/typeandlearn-workflow-fix-2026-10-24/`; they contain no hardcoded keys.

## Resume

1. Read this report. Preserve unrelated local changes and
   `opencode.json`. Check shared quota state; Groq is close to its real daily limit.
   Use normal Ultra free fallback or wait for the genuine reset, without clearing
   old reservations or adding a self-imposed daily app cap.
2. Finish the final Chloë generation → source analysis → semantic review path on
   the final code. Investigate wrong source interpretations and critic anchoring;
   do not add a poem-specific patch or claim format success proves language quality.
3. Run untouched Tasso with source-only reference followed by blind Astra review.
   Its planned source is `Hab' ich verbrochen, dass ich leiden soll?`, with surrounding
   guilt/deserved-suffering lines from the supplied concert file. It has no result.
4. Only after that, broaden frozen critic controls to the other confirmed mistakes
   and complete a fully annotated five-exercise flow. The current exercise spelling
   instruction has offline coverage but no fresh live exercise acceptance batch.
