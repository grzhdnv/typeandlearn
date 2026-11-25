# TypeAndLearn Roadmap

Updated: 25 November 2026

This is the current backlog. The production plan records the target architecture;
checkmarks in the historical issue map do not establish production readiness.

## Import reliability priority

The import audit supersedes the experimental generation priorities below.

- [x] Phase one: persist alignment evidence and truthful status; isolate optional exercise/
  dictionary failures; preserve translation when Unicode/parser alignment is unavailable.
  See [implementation and validation](alignment-readiness-2026-11-12.md).
- [x] Text-addition recovery: idempotent save retries, confirmed language rebuilding,
  persisted exercise drafts/translations and explicit incomplete-hint retries with edit protection.
  See [recovery details](text-addition-recovery-2026-11-12.md).
- [x] Phase two: durable sentence/stage work, current-sentence priority, explicit retry,
  budget/wait/review/unknown-outcome states, pause/resume and transactional fencing.
  See [implementation and acceptance](durable-workflow-2026-11-13.md).
- [x] Phase three: structured many-to-many links and granular highlighting with legacy
  compatibility, repeated occurrences, idioms, edits and explicit gaps.
  See [implementation and validation](structured-highlights-2026-11-25.md).
- [ ] Human linguistic acceptance: review real practice passages and record actionable
  translation/grouping/link errors; infrastructure checks do not establish meaning quality.
- [ ] Simplify competing paths after parity and human quality acceptance.

## Historical prototype priority

The user chose [single-pass Ultra generation and editable annotations](simple-prototype-2026-10-31.md).
This supersedes the critic/NMT acceptance tasks in the historical sections below.

- [x] Checkpoint prior work before implementation (`01c6a25`).
- [x] Use Nemotron Ultra free by default; leave Groq fast-task routing for later.
- [x] Remove automatic source analysis, semantic critics and semantic revisions from normal generation.
- [x] Keep exact occurrence coverage, bounded format repair, provider limits, logs and separate cache provenance.
- [x] Save owner-scoped original/generated annotation corrections without resetting progress; protect stale edits.
- [x] Verify the real Ultra original/exercise/metadata flow and browser save/reload/practice flows.
- [x] Share deterministic, Unicode-normalized top-word selection across display, dictionary and exercise seeds.
- [x] Add dictionary-only repair with saved-content/progress preservation and browser regression.
- [x] Backfill the four existing missing definitions after explicit Wiktionary approval; verify every other field/table is unchanged.
- [x] Add account-language vocabulary with text filtering, search, sorting, source links and pagination beyond the practice preview.
- [x] Reuse saved account-language definitions and offer explicit word-only lookup without automatic external requests on browsing.
- [x] Separate practice preview and exercise seed limits from complete saved-vocabulary ranking.
- [x] Make complete local extraction/counting canonical, retain source forms/POS, and remove AI arithmetic/truncation from the normal vocabulary path.
- [x] Add occurrence-based content/function filters and reversible account-language learned status, with preview/future-target exclusion and preserved counts/exercises.
- [x] Add safe local-only vocabulary refresh and migration/export/erasure coverage; refresh existing saved texts with backup and exact data-preservation checks.
- [x] Preserve German internal apostrophe forms, recover supported omitted-e adjectives, and distinguish unclassified words from other grammatical categories.
- [x] Remove the vague Other words filter; retain miscellaneous data under All and preserve Unclassified for unknown analyses.
- [x] Separate saved definitions from text occurrences with an account-language dictionary; retain legacy conflicts and verify deletion, re-addition, reuse, export and erasure.
- [x] Isolate backend checks/CI from the development database and provider credentials.
- [x] Verify the user's real deletion of three texts against a snapshot and live API: correct counts/source links, preserved definitions, and no unrelated changes.
- [x] Import public article URLs and individual YouTube caption tracks through an editable preview, retaining source evidence and using the existing intake pipeline; see [web import](web-import.md).
- [x] Queue local OpenRouter minute-limit waits across resets without failed attempts or fallback; retain caps and check deletion/job ownership during waits; see [request pacing](request-pacing.md).
- [x] Restore one-sentence-per-request original enrichment after unusable live batch output; retain local-minute queueing and paragraph display.
- Parked experiment: paragraph-aware batching; disabled in normal processing pending live quality/reliability work; see [paragraph batching](paragraph-batching.md).
- [x] Narrow singleton context to immediate neighbors, compact target-only instructions, reduce concurrency to three and validate marked hint positions; see [focused requests](focused-singleton-2026-11-11.md).
- [x] Evaluate focused requests: format/speed improved, 1/3 fully valid; remaining English marker indices need work before full resume; see [pilot results](focused-real-pilot-2026-11-11.md).
- [x] Generate English spans using only source-token IDs and compile highlight markers locally; validate complete in-group links, preserve old display/storage; see [source-ID spans](source-id-spans-2026-11-11.md).
- [x] Separate immediate translation saves from optional durable hint jobs; prioritize current Practice hints, reuse saved hints, retry hints independently and highlight whole groups; see [optional hints](optional-hints.md).
- [x] Reject observed one-character translations/hints, remove the suspect regex output-schema constraint, invalidate old cache provenance and quarantine invalid output; see [incident](single-character-output-2026-11-11.md).
- [x] Test fixed local chunks with Azure plus a full-sentence alignment comparison: direct chunks lose context; aligned hints improve reference/verb cases but idiom and missing-link failures remain; see [Azure pilot](azure-chunks-2026-11-12.md).
- [x] Implement and locally enable opt-in Azure German sentence translation/local hints, missing-link broadening/fallback, exact source occurrences, known-idiom review and character accounting; verify fresh invented smoke, worker persistence and browser behavior; see [pipeline](azure-translation-pipeline.md).
- [x] Replace the unhelpful whole-sentence fallback with explicit partial hints, preserve usable groups, and repair saved fallbacks from cache without retranslating or resetting progress; see [partial hints](partial-azure-hints-2026-11-12.md).
- [ ] Evaluate broader German/idiom quality and unresolved source words; hint availability is not semantic acceptance. Source-span alignment is retained as historical research, not required for normal processing.
- [ ] Use complete practice sessions and collect specific usability/content defects.
- Deferred research: critic redesign, broad model comparisons, NMT alignment and linguistic acceptance scoring.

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

## Translation provider evaluation — 24 October 2026

The [31 October source-grounded critic](hint-critic-results-2026-10-31.md) and frozen comparison are complete. Both arms detect 5/5 bad controls, but hint-only rejects 3/6 valid controls (with-reference: 1/6); the acceptance gate fails. Fallback confounds any causal reference conclusion.
- [x] Implement a separate hint-only audit contract, complete occurrence/relation audits, uncertainty handling and resumable bounded runner.
- [x] Run the frozen eleven-candidate comparison and preserve complete physical-call accounting and coordinator inspection.
- [ ] Add explicit hint/relation IDs; test valid constructions, stylistic expansion and contradictory source evidence in a new frozen evaluation; obtain independent linguistic review.

The [28 October hint-only prototype](contextual-hints-results-2026-10-28.md)
completed with immutable references, but independent review found a material
lost-negation false acceptance and five grouping issues. It is not integrated.
- [ ] Test source-grounded hint-only critique with sentence translation withheld;
  validate both rejection of the observed bad hints and acceptance of valid controls.
- [ ] Preserve necessary noncontiguous constructions while reducing ordinary grouping.

The [27 October continuation](translation-nmt-review-2026-10-27.md) completes blind
AI review and an isolated exact-quotation alignment prototype with 8/8 reviewed
boundaries. Expert review of poetic wording remains required by user decision.
HTML tags retained IDs but did not retain the desired context benefit. Contextual
hint generation with a fixed NMT translation and full exercise costs remain untested.

The [25 October Das Veilchen pilot](translation-nmt-results-2026-10-25.md) is
complete: both NMT providers returned all eight segments and the full poem; the
current free-only pipeline accepted 6/8. Exact source and bounded tooling are saved.
- [x] Complete independent blind sentence/hint review.
- [ ] Obtain German-language expert review of disputed wording; human acceptance remains open.
- [ ] Test discourse-context translation with stable alignment to saved source segments;
  Google full text is a provisional candidate, not a selected provider.
- [ ] Measure complete NMT-plus-hint/review cost before claiming pipeline savings.

- Azure Translator and Google Cloud Translation Basic v2 credentials passed isolated
  connection smoke tests with one 30-character synthetic German input per provider.
  These direct HTTP probes did not use the app's provider ledger. No app integration,
  routing change, or linguistic quality acceptance is established; keys remain in
  ignored local `.env` only.
- [ ] Consider Google Cloud Translation Advanced v3 before deployment for IAM/service
  account authentication, glossaries, and other needed features. Compare models
  separately: changing API edition alone does not establish better translation.
  Verify current pricing; the recurring NMT free credit must not be assumed to
  cover Translation LLM or other model/feature charges.
  References: https://docs.cloud.google.com/translate/docs/advanced/compare-models
  and https://cloud.google.com/products/translate/pricing.
- User direction: app is expected to be noncommercial. DeepL is reference/testing
  only while free credit remains; no paid DeepL production dependency is intended.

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
