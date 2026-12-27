# TypeAndLearn

TypeAndLearn turns source texts into guided language-learning typing practice. The
current application combines a FastAPI backend, a SolidJS frontend, persistent text
storage, local language processing, and optional LLM-assisted metadata, filtering,
translations, and practice-sentence generation.

## Current features

- Practice highlights matching words in the source and the English hint.
- Preview an [article or caption track](docs/web-import.md) before saving it. See [request pacing](docs/request-pacing.md) and [Azure translation](docs/azure-translation-pipeline.md) for provider behavior.
- [Durable jobs](docs/durable-workflow-2026-11-13.md) let individual translations and optional exercises resume independently.
- [Structured links](docs/structured-highlights-2026-11-25.md) distinguish repeated words and shared meanings.
- Missing dictionary entries leave the rest of a text available for practice.
- [Teaching hints](docs/semantic-teaching-hints-2026-11-25.md) use the saved sentence and translation. Hint generation can send both to the configured provider.
- Practice returns to the last text opened in the same browser tab.
- Optional [grammar notes](docs/grammar-notes-trial-2026-11-25.md) appear below the English hint.
- When caption timing is unambiguous, the source warning links to the relevant point in the video.
- Optional Jev review can request one revision of an inadequate hint.
- See [Mac mini deployment](docs/mac-mini-deploy.md) for the invite-only setup with Cloudflare Access.

Older evaluation records use relative paths and redacted provider request IDs.

## Earlier milestones

Saved dictionary definitions now belong to the account and language, independently
of texts. Deleting a text updates vocabulary counts/source links while preserving
shared definitions and learned status; definitions are reused when a word returns.
Existing definitions were migrated with conflicting entries retained. Real deletion
of three texts was verified against a snapshot: counts and sources updated, all
50 saved definitions preserved, and unrelated data unchanged. Latest checks: **299 backend / 43 frontend / 62 Chromium**. Backend checks and CI now use
a disposable default database with provider credentials disabled.

The [simpler local prototype](docs/simple-prototype-2026-10-31.md) uses Nemotron Ultra free by default, with no automatic fallback. Translations/hints and metadata are generated without semantic critics; five exercises use one drafting call plus five annotation calls. Structural checks and bounded format repair remain. Original and generated translations/hints can be corrected and saved from the practice page. Groq fast-task routing is deferred.

Reviewed translations and hints are saved. Poetic forms now use the broad Poetry category, including legacy labels on readback. Native text replacement preserves accent selection and corrects provisional base-letter scoring; the user confirmed both Option+U and macOS hold-letter/number accent input work.

Previous elision checkpoint: **296 backend / 43 frontend / 62 Chromium**. **Vocabulary** retains all locally extracted words, including articles and prepositions, with original forms/POS, account-language totals and text filtering. Word-type and learning-status filters separate browsing from target selection. The visible word types are All, Content, Function and Unclassified. **Mark learned** hides a word from frequency previews and future exercise targets across the account's texts in that language; **Learn again** restores it. Counts and saved exercises are preserved. Existing vocabulary was refreshed locally with a private backup and exact preservation checks; no AI/dictionary requests were made. German internal adjective elisions now preserve source spelling and recover supported full-form analyses; unresolved words are labeled Unclassified. Next: continue real practice.

## Historical implementation and quality experiments

Dated entries below describe earlier routing, prompts and acceptance policies. The current prototype supersedes their next-step statements; original evidence remains unchanged.

The [31 October source-grounded critic](docs/hint-critic-results-2026-10-31.md) is implemented and live-tested on eleven frozen candidates. Both arms detect all five bad controls, but hint-only rejects three of six valid controls (with-reference: one). The critic gate fails; fallback/model differences prevent a causal reference conclusion. Full checks pass: 255 backend / 38 frontend. Next: explicit audit IDs, valid-construction/meaning calibration and independent linguistic review in a new frozen experiment. Production integration and expert wording review remain open.

The [28 October hint-only prototype](docs/contextual-hints-results-2026-10-28.md)
keeps the aligned NMT translation immutable. The app passed seven of eight hint
sets, but independent review found a material lost-negation false acceptance and
five grouping issues. The prototype is not ready for integration; expert wording
review remains open. Full checks pass (246 backend / 38 frontend). Production
routing and saved user data are unchanged. Next: source-grounded hint-only critique
with negative and valid regression controls.

The [27 October blind review and alignment prototype](docs/translation-nmt-review-2026-10-27.md)
reviews all saved candidates and maps the unchanged full-poem English to eight
source IDs. Independent boundary review passes 8/8; Google’s poetic `matt` wording
awaits a German-language expert at the user’s request. Accepted hints still show
over-grouping. Full checks pass (241 backend / 38 frontend); production routing
is unchanged. The HTML-ID trial retained IDs but lost the desired context benefit.

The [Das Veilchen NMT comparison](docs/translation-nmt-results-2026-10-25.md)
(25 October) preserves the exact source fixture and frozen evaluation spec. Azure
and Google each returned eight segment translations plus the full poem; the
current free-only translation/hint/review workflow accepted six of eight segments.
Google full text is promising in preliminary coordinator inspection, while Azure
has direction/reference errors. Blind independent/human review and stable segment
alignment remain pending; production routing is unchanged.

Active local v2 prototype. Local repairs verified on 19 October 2026: text intake,
metadata editing, original and generated practice navigation, reset, saved progress,
results, and history. The latest checks (24 October) cover 228 backend tests, 38 frontend unit
tests, and 52 Chromium browser regressions. A live synthetic comparison verified
five languages, metadata, generated exercises, and real DeepSeek fallback.

The [concert-text reasoning/model evaluation](docs/concert-model-evaluation-2026-10-24.md)
completed 26 live task runs, with 23 anonymous candidates independently reviewed
by Astra. Groq low was strongest in this small sample; high reasoning did not
improve outcomes, and Dots/Super VL are not demonstrated quality upgrades.
Five app-accepted tasks had clear reviewer-identified defects. Current routing
remains Groq low → Ultra free → capped DeepSeek; hint/critic reliability remains
an acceptance blocker. No paid fallback was used in this evaluation.

The [indexed workflow follow-up](docs/indexed-workflow-followup-2026-10-24.md)
replaces model-copied source words and audit indices with local occurrence binding,
handles empty native audits and compacts format repairs. Groq accepted the final
empty-audit schema; French controls distinguish a wrong negative gloss from valid
ellipsis. Chloë semantic acceptance remains open. Work is saved for continuation;
all evaluation runners are stopped and the development app remains running.

New intake treats semicolons as sentence breaks, including lowercase/short clauses
and text without following whitespace. Chloë's body splits from one 76-word
sentence into four segments (longest 39 words), with original source preserved.

Top-frequency word chips show occurrences in the current text at the upper right
and totals across the account’s saved texts in that language at the lower right.
Language totals include the current text and do not grow from repeated practice.
The aggregation is verified on SQLite and PostgreSQL 18 (12 live tests in the current suite).

The Logs page shows source-linked LLM prompts/responses, task/provider/model,
timing, HTTP status, input/output/cache tokens and estimated cost. Each transport
attempt is recorded, including fallback, repair and locally blocked requests. A
daily usage bar includes pending/unconfirmed reservations and the UTC reset.
Full content is captured for new requests only; prior prompt/response bodies are
unavailable. Logs are account-private and are removed with their text/account.

Enrichment failures now distinguish token reservations, daily/monthly paid limits,
provider rate limits, credentials/connectivity and invalid output. Safe explanations
are visible on library cards and the practice page, including UTC reset times for
application limits. Completed work remains available for retry.

Absent author/category values are normalized on intake, inference, edits and API
readback, including legacy serialized nulls. Clearing either field is persisted;
explicit edits remain protected from later inference.

Core library and original-text practice work without provider credentials when a
supported language is selected during intake. Automatic metadata, translations,
and generated drills require a configured provider; failures remain visible while
the original text stays available.

Owner-scoped data, JWT backend support, a job queue, and analytics are implemented,
but this remains a local development app. API intake, retry, and regeneration now
use one durable queue consumed by the local embedded worker or standalone workers.
Upload saves the source and job before any NLP or provider work; preparation and
metadata/filtering run in the worker with durable checkpoints.
SQLite and PostgreSQL 18.6 concurrency, lease loss, crash budgets, and recovery
across owners are tested locally. PostgreSQL startup migrations now serialize
across API/workers and accept the existing long revision IDs.
The staging workflow
builds and smoke-tests containers without deploying a hosted service. Private-beta
security, cross-browser/accessibility, recovery, and deployment acceptance remain
unfinished. See [the roadmap](docs/roadmap.md).

The OpenRouter free-only comparison completed on 20 October: Ultra 550B and Dots
280B completed all seven final tasks with reasoning disabled; Super 120B returned
upstream 404s. A MiniMax M3.1 Flash follow-up passed 7/7 using prompted JSON output
and mandatory low-effort reasoning. MiniMax is the leading free challenger in this
small sample, with Ultra as an alternative. A subsequent five-language technical
acceptance pass saved ten translations and 25 drills with no missing UI hints;
see [acceptance and content-use scope](docs/minimax-acceptance-2026-10-20.md). MiniMax
was activated in the local profile with user approval: Groq → MiniMax → capped
DeepSeek. CEFR estimates/exercise style still need review. Repository defaults
remain Groq/DeepSeek. See the
[evaluation report](docs/openrouter-evaluation-2026-10-20.md). Local PostgreSQL 18
acceptance now passes; reproduce recovery on protected staging, improve CEFR/exercise
quality, and expand realistic multilingual practice coverage before private beta.

Hints now default to individual contextual words and group only minimal idioms or
grammatical constructions, with no fixed word-count cap. Multiword output must
identify its construction and explain why splitting would mislead; cache reuse
checks the same requirements. The reported second-sentence hint grouping is
repaired locally. See [hint granularity](docs/hint-granularity-2026-10-21.md).

The formerly failed text now has completed enrichment: all 12 source translations
and five translated drills are available, with saved completion preserved. IME
Backspace/shortcut handling and duplicate final-input commits are fixed and covered
by five new browser regressions, including real Chromium composition. The native
macOS hold-and-number picker remains unverified; see
[IME acceptance](docs/ime-input-acceptance-2026-10-21.md).

A [clean-context Astra review](docs/learning-quality-review-2026-10-21.md) of the
historical German/French/Italian synthetic sample identified construction-hint
errors, weak exercise contexts and likely low CEFR labels. It is an AI quality
baseline, not human gold labels or acceptance of current prompt outputs.

The [fresh current-prompt comparison](docs/current-prompt-quality-2026-10-21.md)
completed all three synthetic languages and a second clean-context Astra review.
Some hint constructions improved, but a new clock-time mistranslation, persistent
French hint/CEFR issues and weak exercise scenarios prevent quality acceptance.
The [systematic pipeline](docs/systematic-learning-quality-2026-10-22.md) and
[bounded follow-up](docs/learning-quality-followup-2026-10-22.md) add source-bound
hint vocabulary, candidate-blind source analysis, per-hint meaning/chunk audits,
separate task rubrics, source-copy rejection and context-aware reviewed caching.
New exercise drafts are annotated through the original-text translation path;
semantic revision is bounded and partial exercise sets cannot publish.

The final German/French/Italian synthetic flow saved six original translations
and fifteen drills with successful readback. **Linguistic acceptance remains open**:
the critic falsely accepted four of 26 labeled defects; twelve valid candidates
were accepted, and one disputed label was excluded from scoring. A free reviewer
probe also missed four of six observed defects. Final outputs have no new
independent Astra review, and CEFR remains provisional (Italian is Unrated).
The bounded experiment passed 183 backend / 35 frontend / 46 Chromium checks. Test-only quota overrides
were authorized; normal local limits, paid caps and routing are unchanged.
The bounded experiment is finished; no further inference or redesign is scheduled.
Native input, Logs UI and protected staging remain open; changes are unpublished.

New-text intake (23 October): recognized leading title/author headers now populate
metadata and are excluded from practice, vocabulary and drill input. The complete
submitted source stays available. Ambiguous opening verse is preserved unless its
header role is confirmed before sentence preparation; retries cannot shift saved
progress. Existing imports are untouched. See [header intake acceptance](docs/intake-headers-2026-10-23.md).

Prompt cleanup (23 October): active system instructions are 43.9% smaller by UTF-8
bytes, retaining the source/review stages and validators. Task inputs are compact
JSON objects; reviewer inputs no longer nest escaped label-based prompts. Logs
shows decoded messages and responses by default, with raw JSON/schema expandable.
Prompt cache version is `v10-compact-inputs`. See [prompt compaction](docs/prompt-compaction-2026-10-23.md).

Local model profile (23 October): Groq remains primary for generation, metadata
and reviews. The user-selected free OpenRouter fallback is Nemotron Ultra, with
reasoning disabled and typed tool output, followed by the existing capped DeepSeek
provider. The retired MiniMax free endpoint is removed from local routing. Catalog
preflight continues to enforce explicit zero pricing. The development app is running. Repository defaults remain Groq.

Local test allowance (23 October): the user requested uncapped testing. Ignored
local configuration uses `DAILY_TOKEN_LIMIT=0`; Logs shows no app token cap while
retaining all actual and unknown usage. Provider limits and existing paid-spend
caps still apply. `OPENROUTER_RPD=0` disables the duplicate local free daily counter.
Repository defaults remain capped. Latest verification: 216 backend / 38 frontend /
52 Chromium; lint/types/build pass.

Provider pacing follow-up (23 October): Groq now uses the supplied 8,000 TPM
allowance. The local profile and `.env.example` now set
`GROQ_MAX_WAIT_SECONDS=2`: longer known waits immediately select the configured
fallback. Chloë finished before the backend reload, which activated this setting.
Library/practice shows capacity waits.
Logs refreshes requests every two seconds while visible, preserves expanded details,
and updates completed responses; usage refreshes every 15 seconds. Unavailable free
OpenRouter models can select the next configured fallback while paid caps and
free-only OpenRouter checks remain enforced. Generic invalid requests still stop.
This addresses transport reliability, not linguistic acceptance or metadata-header
removal. See [provider pacing acceptance](docs/provider-pacing-2026-10-23.md).

## Repository layout

- `apps/backend` — FastAPI API with routes, schemas, services, repositories, and core configuration
- `apps/frontend` — SolidJS UI organized by feature
- `packages/shared/contracts` — shared API contract artifacts
- `tests` — repository-level tests and fixtures
- `docs` — current architecture, migration, and roadmap documentation
- `archive` — historical plans, prototypes, v1 code, and migration data

## Requirements

- Python 3.14
- [uv](https://docs.astral.sh/uv/)
- Node.js 26 or newer with npm 10 or newer (use the version in `.nvmrc` to match CI and the Docker build)

## Setup

Create the local environment file if it does not already exist:

```bash
cp .env.example .env
```

For AI features, set `OPENROUTER_API_KEY` in `.env` for the default Nemotron Ultra free model.
Install the locked dependencies:

```bash
npm run bootstrap
```

`DATABASE_URL` is optional. When it is unset, the backend uses the ignored local
SQLite database at `apps/backend/data/db.sqlite`. The default model is free Nemotron Ultra
`nvidia/nemotron-3-ultra-550b-a55b:free` through OpenRouter, with typed tools and reasoning disabled.
`FALLBACK_MODELS=[]` keeps failures visible without automatic provider switching. Groq is retained
as an optional adapter for future fast tasks. Explicitly configured paid fallback remains subject
to the existing daily/monthly caps. Catalog pricing, quota reservations, bounded format repair,
and actual-model usage accounting remain enforced. See [the current prototype decision](docs/decisions/0010-simple-prototype.md).
All limits and price estimates are documented in `.env.example`.

Provider credentials are optional for library access and original-text practice.
Select German, French, Italian, Spanish, or English when adding text without AI.
Do not commit `.env`.

Bootstrap installs the pinned spaCy 3.8.0 small pipelines for German, French,
Italian, Spanish, and English from the official
[spaCy model releases](https://github.com/explosion/spacy-models/releases).
They are included in `uv.lock`; no separate model-download command is needed.
Keep spaCy on the compatible 3.8 series until upgrading the models together.

## Run locally

From the repository root, start both services:

```bash
npm run dev
```

Open [TypeAndLearn](http://127.0.0.1:3000). The backend API docs are at
[localhost:8000/docs](http://127.0.0.1:8000/docs). Both services bind to localhost,
reload during development, and stop together on Ctrl+C.

The API starts one queue consumer by default, so local enrichment needs no extra
terminal. To use dedicated workers, set `EMBEDDED_WORKER_ENABLED=false` for the API
and run `.venv/bin/python apps/backend/worker.py` against the same database and
provider settings. Docker Compose uses this dedicated-worker arrangement.
Both modes use identical leases and heartbeats; shutdown drains the active job.
See [queue verification and recovery limits](docs/queue-acceptance-2026-10-20.md)
and [background intake acceptance](docs/intake-acceptance-2026-10-20.md).
While preparation runs, the practice page shows a saved-source preview. With an
explicit language, original practice becomes available after local sentence
preparation, before optional metadata and AI enrichment finish.

To run them in separate terminals instead:

```bash
npm run dev:backend
# In another terminal, also from the repository root:
npm run dev:frontend
```

## PostgreSQL development

Compose uses pinned PostgreSQL 18.6 with a new `postgres18_data` volume mounted at
`/var/lib/postgresql`. Existing PostgreSQL 16 volumes are separate; starting the
new volume creates a fresh database. The local `npm run dev` flow still defaults
to SQLite unless `DATABASE_URL` selects PostgreSQL. See the
[PostgreSQL acceptance and upgrade notes](docs/postgresql-acceptance-2026-10-21.md)
for the original 10 live tests, startup repair, synthetic 16-to-18 rehearsal and remaining
staging gates.

The practice view includes a collapsed “How to type special characters” guide below
the translation shortcuts. It lists only letters found in the selected original
text or generated drills, groups Mac U.S./ABC shortcuts, and provides keyboard-layout
help for other letters and layouts.

## Quality checks

Run the same check groups used by GitHub CI:

```bash
npm run check           # quick: lint, backend and frontend checks
npm run test:e2e        # browser tests
npm run check:migration # forward, rollback and re-upgrade on disposable SQLite
```

For all required CI groups, install Chromium (`npx playwright install chromium`),
have Docker with Buildx available, and point `TYPEANDLEARN_TEST_POSTGRES_URL` at a
disposable PostgreSQL 18 database named `typeandlearn_acceptance`. Then run:

```bash
npm run check:ci
```

The full check uses the same single-worker browser configuration and retry policy as CI.
You can also run `npm run check:postgresql` or `npm run check:docker` separately.
The PostgreSQL check requires an explicit acceptance URL and never defaults to
the development database. Docker validation builds both images without publishing
them.

Playwright writes an HTML report to `playwright-report/` and retains failed-test
traces and screenshots in `test-results/`. Open the report locally with
`npx playwright show-report`, or download the `playwright-diagnostics` artifact
from the GitHub Actions run within seven days.

Browser tests start isolated services on ports 13000/18000, use a temporary
SQLite database, and disable provider keys; they never reuse the personal library
or development servers. Backend tests use real spaCy pipelines and temporary SQLite databases. Automated API
tests replace external LLM and dictionary calls with fixtures and need no API key.

If background text preparation reports a missing language model, rerun `npm run bootstrap` and
restart the backend. If ports 3000 or 8000 are occupied, stop the other local server
before starting this one.

## Dependency maintenance

Dependabot checks the uv lockfile, both npm projects, GitHub Actions, Dockerfiles
and Compose images every week. Compatible Python and npm updates are grouped to
reduce review overhead. Security updates can open separate grouped pull requests.
PostgreSQL major upgrades require a planned migration. Review and merge update
pull requests after the required CI checks pass.

The required CI aggregate includes Dependency Review on pull requests, which fails
when a newly introduced dependency has a high or critical advisory. The independent
Dependency Audit workflow scans the full existing Python and npm dependency trees
on dependency changes, every Monday, and on demand. Existing advisories are reported
even while incremental remediation pull requests are being reviewed.

Run the same full-lockfile audit locally with uv 0.13.7 or newer and Node.js:

```bash
npm run audit:dependencies
```

The Python audit targets Python 3.14 on Linux x86-64. Both npm lockfiles include
development dependencies. All three reports are written to `dependency-audit/`,
and the audit exits nonzero if any scan finds an advisory or encounters an error.
GitHub retains the JSON reports in the `dependency-audit` workflow artifact for
14 days, including failed runs. Review Dependabot alerts under the repository's
Security tab.

## Project documentation

- [Roadmap](docs/roadmap.md) — authoritative current backlog and completed baseline
- [Production plan](docs/production-plan.md) — production architecture, Monkeytype
  lessons, LLM policy, quality gates, delivery sequence, and launch criteria
- [Architecture Decision Records (ADRs)](docs/decisions/index.md) — foundational
  engineering and design decisions (ADRs 0001–0009)
- [Typing Behavior Specification](docs/behavior-spec.md) — authoritative input handling,
  state machine, and metric calculation rules
- [Milestone & Issue Map](docs/issue-map.md) — actionable issue tracking for M1–M6
- [Architecture](docs/architecture.md) — runtime services and code boundaries
- [Data flow working map](docs/data-flow.md) — editable, layered current and target
  application flows with annotation prompts
- [Migration guide](docs/migration-guide.md) — v1-to-v2 path and command changes

Historical planning documents remain available under `archive/plans/` for context;
they are not the current backlog.

## Legacy v1

The final collaborative coding-club version is preserved at both the `legacy/v1`
branch and the immutable `v1-final` tag:

```bash
git fetch origin --tags
git switch legacy/v1
```

## Jev hint review

Set `JEV_HINT_REVIEW_ENABLED=true` and `TYPESAFE_API_KEY` in the backend environment, then restart the backend and worker. With review enabled, newly generated original and exercise hints go to TypeSafe's pinned Jev 1.14.0 with their sentence, saved translation, source occurrences, English links and optional grammar note. Each group receives a yes/no adequacy probability and a separate diagnostic judgment in the same request. The backend logs requests and responses in provider history. The review service is optional and disabled by default.

Adequate groups pass. Hints below the adequacy threshold go back to the configured hint generator in one targeted revision. Jev reviews those replacements once. Unclear wording goes directly to source review; unresolved learning hints stay unavailable while accepted groups and the sentence translation remain usable. A reviewer service failure leaves the job eligible for the existing hint failure/retry flow. Existing saved annotations are updated only through the existing hint-generation paths.

`JEV_HINT_MIN_ADEQUACY` controls the minimum estimated probability that the hint is adequate, initially 0.70. This is an experimental operating point. Review judgments appear under the `hint_adequacy` task in provider history.

The [ten-sentence Jev pilot](docs/evaluations/jev-hint-adequacy-2026-11-26.md) reports false rejections, missed errors and review latency.
