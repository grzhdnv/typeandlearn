# TypeAndLearn Roadmap

Updated: 24 October 2026

This is the current backlog. The production plan records the target architecture;
checkmarks in the historical issue map do not establish production readiness.

## Verified local baseline

- FastAPI/SolidJS app with SQLite persistence and Alembic migrations.
- Text intake with optional AI metadata and explicit language selection for offline use.
- Library browsing, metadata save/reload, deletion, and truthful enrichment failures.
- Original and generated typing practice, sentence-specific restart/reset, keyboard
  controls, saved original-text completion progress, results, and practice history.
- Provider routing, owner scoping, backend JWT validation, analytics, and export/delete
  implementations with automated backend coverage.
- Ruff, Python type checking, frontend type checking and build, 228 backend tests,
  38 frontend unit tests, and 52 isolated Chromium browser regressions.
- Live synthetic comparison across five languages, metadata, exercises, and a real
  DeepSeek fallback flow; shared quotas and approved $0.50/day and $5/month limits.

## Completed: OpenRouter free-model comparison

- [x] Verify current models/limits and implement an offline-tested free-only adapter.
- [x] Compare Ultra 550B, Dots 280B, and Super 120B on synthetic fixtures. Ultra and
  Dots passed 7/7 with reasoning off; Super returned upstream 404s. See
  `openrouter-evaluation-2026-10-20.md`. Groq/DeepSeek defaults remain unchanged.
- [x] Compare MiniMax M3.1 Flash via prompted JSON output: 7/7 with mandatory low
  reasoning, better hint lookup coverage than Ultra in this small sample.
- [x] Normalize/validate hint coverage and run the real MiniMax pipeline in all five
  languages; verify the three-provider fallback chain. See `minimax-acceptance-2026-10-20.md`.
- [x] Review MiniMax content-use terms and document opt-in routing. Global defaults
  remain unchanged; no blanket no-training/ZDR commitment was established.
- [x] Establish a clean-context AI quality baseline for the German/French/Italian
  synthetic sample; see `learning-quality-review-2026-10-21.md`.
- [x] Regenerate the same three-language synthetic cases with current prompts and
  complete a fresh Astra review; see `current-prompt-quality-2026-10-21.md`.
- [x] Implement source-only exercise drafting followed by separately reviewed
  translation/hints, bounded semantic revision, context-aware reviewed caching and
  source/level/lexical-unit context. See `systematic-learning-quality-2026-10-22.md`.
- [x] Finish bounded live validation of the final staged German/French/Italian
  path and measure reviewer errors. See `learning-quality-followup-2026-10-22.md`.
- [ ] Establish linguistic acceptance: final critic misses 4/26 labeled defects;
  the six-case free probe also misses four. Final v9 outputs lack independent
  Astra review; current technical completion is not quality acceptance.
- [ ] Resolve semantic hint/translation errors and weak exercises, and calibrate
  CEFR with independent references; compare again after actual improvements.

## Concert-text evaluation — 24 October

- [x] Compare Groq low/high, Dots3-Note, Nemotron 3.5 Super VL and Ultra on fixed
  concert-text tasks, using shared quotas and no paid fallback. Include one
  larger-budget high diagnostic. Astra independently reviewed 23 blinded candidates.
- [x] Split semicolon clauses during new intake, including lowercase/short clauses
  and unspaced semicolons, without rewriting stored source/progress.
- [ ] Resolve source-bound schema/analysis completion and the five clear critic
  misses among 16 accepted tasks. Add frozen concert counterexamples before
  changing model defaults; a global high switch is unsupported by this sample.
  See `concert-model-evaluation-2026-10-24.md` for qualified findings and accounting.

Indexed follow-up saved for continuation: occurrence binding, required audit maps,
empty-audit native compatibility and compact repairs are implemented. French
calibration distinguishes the bad restriction hint from valid ellipsis; Chloë
semantic errors remain open. Final normal-routing run stopped during source
analysis; untouched Tasso has not run. See `indexed-workflow-followup-2026-10-24.md`.

## Immediate follow-up

- Local testing is now explicitly uncapped at the app-token level; usage, unknown
  reservations, real provider throttles and paid caps remain enforced. No wait for
  the app's former daily reset is needed. Validate the final length-aware path and
  Groq primary with user-selected Nemotron Ultra free fallback on the next launch; MiniMax's free
  launch ended 22 October and it is removed from local routing. Fallbacks are Nemotron Ultra,
  then capped DeepSeek. No new model comparison was launched.

- Groq pacing uses the supplied 8,000 TPM allowance with up to 120 seconds of
  capacity waiting and an active UI status. Unavailable free-model preflight can
  continue to the next configured fallback; ordinary invalid requests still stop.
  See `provider-pacing-2026-10-23.md` for the real-flow result and limits.
- New-intake title/author header exclusion is implemented with immutable raw source,
  conservative confirmation and frozen practice boundaries. Existing imports remain
  unchanged. See `intake-headers-2026-10-23.md`; verify broader real-text metadata
  quality separately from the passing offline/browser acceptance.

- Formerly failed text: read-only inspection confirms completed enrichment, all
  12 translations/five translated drills and preserved completion; no retry needed.
- Verify real-provider Logs with a fresh synthetic request; no new inference was
  triggered during the IME follow-up and the Logs page had no captured requests.
- Minimal-hint prompting and structural validation cover output/cache reuse, with explained
  idiom/construction exceptions and a local repair of the reported saved hints.
  Historical and fresh current-prompt Astra reviews are complete. Address confirmed
  semantic/contextual-hint errors and exercise plausibility. A general staged
  generation/review path now completes the final three-language synthetic flow.
  The bounded follow-up preserved four false accepts, disputed labels and raw
  results; no further redesign or model comparison is scheduled. Structural
  checks and AI review alone do not establish expert-validated quality.
- IME Backspace/shortcut ownership and final-input duplication are fixed, with five
  new regressions including real Chromium composition. Actual macOS hold-and-number
  accent selection remains unverified; see `ime-input-acceptance-2026-10-21.md`.
- Review the checkpointed IME follow-up, quality pipeline and earlier local
  features before publishing.

## Next: reliable processing and realistic practice

- [x] Unify API and standalone worker dispatch through durable leases. SQLite
  concurrency, expired-worker fencing, crash budgets, and queue resumption across
  owners are verified; local PostgreSQL 18 acceptance is now verified. See
  `queue-acceptance-2026-10-20.md` and `postgresql-acceptance-2026-10-21.md`.
- [x] Move intake preprocessing, metadata, and vocabulary filtering off the HTTP
  fast path. Source/job persistence precedes all NLP/provider work; preparation
  checkpoints, user edits/progress, missing-model recovery and browser polling are
  verified. See `intake-acceptance-2026-10-20.md`.
- [x] Verify local Groq/DeepSeek retry classification, quota reservations, actual-model
  usage accounting, and daily/monthly spend caps; PostgreSQL reservation concurrency
  is also verified.
- [ ] Exercise longer multilingual texts, mobile keyboards, real IME/dead keys,
  screen readers, and more browsers; broaden accessibility checks beyond the
  tested results-dialog focus containment.
- [x] Add a text-aware, keyboard-accessible special-character guide below translation
  shortcuts, with Mac U.S./ABC instructions and fallback layout guidance.
- [x] Show current-text and account-language vocabulary frequencies on each word
  chip; verify ownership, language isolation, deletion, Unicode and mobile layout.
- [ ] Repair and validate shared contract artifacts against the runtime API.
- [x] Normalize absent author/category metadata, hide legacy null badges and persist
  explicit clearing without allowing inference to overwrite user edits.
- [x] Preserve actionable, content-free enrichment failure reasons through SDK and
  queue boundaries; expose quota/reset/validation messages in library and practice.
- [x] Add source-linked LLM request history with prompt/response details, per-attempt
  timing/model/status/tokens/cost, private export/erasure and a daily allowance bar.
- [ ] Replace remaining placeholder product copy and clarify empty legacy records.
- [x] Verify local PostgreSQL 18.6 migrations, startup serialization, queue concurrency,
  expiry/heartbeat/crash recovery and isolated Compose volume persistence; the original 10 live
  tests plus a synthetic PostgreSQL 16-to-18 dump/restore rehearsal. See
  `postgresql-acceptance-2026-10-21.md`. The current suite has 12 live tests,
  including account-language vocabulary aggregation and request-log privacy/usage.

## Before private beta

- [ ] Complete browser authentication/session integration and security review.
- [ ] Deploy a real protected staging service; current workflow builds/smoke-tests only.
- [ ] Reproduce PostgreSQL migration/recovery and operational backup/restore on
  protected staging, including previous-application-version compatibility.
- [ ] Rehearse provider outages, load, recovery, and observability on staging.
- [ ] Complete legal/privacy/contact surfaces and sample-text licensing review.

## Historical reference

The production plan and issue map preserve the original M0–M6 sequence.
The `legacy/v1` branch and `v1-final` tag preserve collaborative v1.
