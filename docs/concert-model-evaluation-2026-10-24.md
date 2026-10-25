# Concert-text model and reasoning evaluation — 24 October 2026

**Keep Groq low for now. A blanket high-reasoning switch did not improve this
sample. Neither new OpenRouter model is a demonstrated quality upgrade.**
The strongest finding is unreliable hints and imperfect self-review: Astra found
five clear defects among the 16 tasks the app accepted. These are preliminary
LLM-reviewed observations, not human gold labels or general model rankings.

## What was tested

Five fixed tasks per profile: Chloë's first semicolon-delimited German segment,
Arianna's Italian dream sentence, a French restriction/partitive ambiguity case,
Chloë metadata/header extraction, and five new German exercise drafts.
The three translation tasks use the actual generation → independent source analysis
→ semantic review path, with the existing bounded revision and schema repair.
Exercise drafts are reviewed but their subsequent five translation/annotation jobs
were intentionally excluded from this bounded batch. No personal library item or
saved practice progress was changed.

Profiles were Groq GPT-OSS 120B low/high and free OpenRouter Dots3-Note Preview,
Nemotron 3.5 Super VL, and the existing Nemotron Ultra baseline (reasoning disabled
for all three OpenRouter profiles). Exact identifiers and outputs are in the
[results](evaluations/concert-reasoning-2026-10-24.results.json).
The [dataset/provenance](evaluations/concert-reasoning-2026-10-24.dataset.json)
records source excerpts, six file hashes, segmentation and prompt hashes.

Both main Groq profiles used a 3,072-output-token ceiling; other profiles used the
same ceiling. A separate Italian-only high-reasoning diagnostic used 4,096.
Neither changed app defaults. A 90-second network timeout and 360-second case
limit applied equally. No fallback was enabled, so failures belong to that profile.
Prompts were unchanged during inference: every one of 82 logged requests matches
the archived prompt text/hashes. Preview availability and pricing were checked in
the [official catalog](https://openrouter.ai/api/v1/models) before inference;
free-only routing and explicit zero-price checks stayed enabled for every call.

## Results

Astra columns are **pass / clear material defect / borderline / unavailable**.
They assess available final candidates, including candidates whose later pipeline
stages failed. They are not the same denominator as app-completed tasks.
Original reviewer verdicts and subsequent confidence qualifications are preserved
in the [Astra evidence](evaluations/concert-reasoning-2026-10-24.astra-review.json).

| Profile | App completed | Astra P / D / B / unavailable | Total seconds | Network seconds | Reported tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| groq-low | 4/5 | 3 / 0 / 1 / 1 | 422.1 | 26.6 | 20,402 |
| groq-high | 3/5 | 2 / 1 / 1 / 1 | 559.7 | 77.7 | 23,987 |
| dots-off | 4/5 | 1 / 4 / 0 / 0 | 110.1 | 106.7 | 23,392 |
| super-vl-off | 1/5 | 3 / 1 / 0 / 1 | 301.2 | 293.2 | 25,887 |
| ultra-off | 4/5 | 2 / 3 / 0 / 0 | 199.3 | 196.8 | 21,413 |
| groq-high-wide | 0/1 | 0 / 1 / 0 / 0 | 129.0 | 26.3 | 4,845 |

The last row is a single-case diagnostic, excluded from the main five-task
comparison. Groq low's Italian hint and Groq high's exercise naturalness verdict
were explicitly qualified by Astra as borderline; they are not counted as certain
failures. Grouping preferences alone were not treated as clear semantic defects.

Groq low's 422 seconds included about 396 seconds of quota/preflight/validation
overhead; its actual network time was about 27 seconds. Groq high used about 78
network seconds and 482 seconds of overhead. These isolated tests allowed quota
waits of up to 65 seconds to keep the requested model fixed. The interactive app
still uses the configured two-second Groq wait and can fall back sooner.
Timings are single serial batches, include shared quota state, and are not a
randomized latency benchmark. The final Groq diagnostic overlapped OpenRouter
work on a different provider; each provider still had at most one evaluation
request in flight.

Concrete observations:

- **Groq low:** three Astra passes, one borderline hint judgment, and no candidate
  for Chloë after two provider schema failures. The Italian full translation was
  compatible; the hint omitted an encoded verbal function, with materiality
  depending on the learning-unit policy. This is the strongest profile here,
  with an unresolved schema failure and a limited sample.
- **Groq high:** the Italian candidate changed spatial proximity to being close
  to attaining someone. Source-analysis schema failures prevented completion.
  The 4,096-token diagnostic repeated the semantic error and failed source analysis
  again; increasing the allowance did not resolve it. Provider error bodies did
  not establish whether output budget caused those failures. High's exercise
  concern was a subjective naturalness issue, not an ungrammatical sentence.
- **Dots3-Note:** fastest complete batch, but four clear candidate defects. Examples
  included *Mir's* → “to me is,” Italian hints that simply repeated Italian tokens,
  invented French auxiliary “avéir,” and generated German containing “would” and
  “küssse.” Three clearly defective tasks were nevertheless accepted by the app.
- **Super VL:** one initial NVIDIA 502, failures in source-analysis/semantic review,
  and only metadata completed. Its French and practice candidates passed Astra
  despite app semantic rejection; its Italian candidate had broken English and
  wrong pronoun analysis. This is mixed candidate quality and weak workflow
  reliability, rather than five unavailable requests.
- **Ultra:** four app completions, but Astra found Italian proximity/experiencer
  errors and a standalone “not” gloss for restrictive *ne … que*. Both accepted
  tasks demonstrate critic misses. Its Chloë candidate also had incorrect grammar
  claims/incomplete hints and failed the workflow. Metadata and exercise drafts
  passed independent review.

All five explicit title/author/header metadata candidates passed Astra. That does
not establish calibrated CEFR assessment or author recognition without a byline.
No profile completed the Chloë fragment through the entire app workflow.

## Independent review

The user explicitly selected GPT-6 Astra. A clean-context Astra agent first read
source-only inputs and prepared independent reference notes. It subsequently
reviewed 23 anonymous candidates in shuffled-by-hash order, with no model identity,
reasoning setting, timing, app status, generator rationale or prior evaluation
labels. A regression test verifies the packet excludes those fields. Model labels
were joined only after the final review and confidence qualification were frozen.

Across the 23 candidates, Astra returned 11 passes and 12 original material
verdicts. Its separate confidence audit qualified two as borderline, leaving ten
clearly source-grounded findings (including the separate diagnostic). Among the
16 app-accepted main tasks, nine passed Astra, five had clear defects, and two
were borderline. Two Super VL candidates passed Astra but were semantically
rejected by the app. This indicates both false acceptance and unnecessary
rejection in the current review path, subject to the limits of an LLM reviewer.

## Quotas and accounting

| Provider | Physical requests | Reported tokens | Unreported reservations retained | Quota-accounted total |
| --- | ---: | ---: | ---: | ---: |
| Groq | 32 | 49,234 | 46,157 | 95,391 |
| OpenRouter | 50 | 70,692 | 4,422 | 75,114 |

There were **zero 429 responses**, no quota resets, no cleared unknown reservations,
and no paid fallback. The extra 100,000-token Groq batch ceiling was never hit;
actual account limits remained enforced by the same shared ledger as the app.
Inference stayed serial within each provider. Ledger estimated cost is zero.
Missing usage from schema/provider errors is not treated as zero consumption:
50,579 estimated tokens remain conservatively reserved across both providers.
See [accounting](evaluations/concert-reasoning-2026-10-24.accounting.json).
Astra used the requested harness reviewer rather than an application provider call.

## Semicolon fix

New intake now treats semicolons as sentence terminators while preserving them in
practice text. Lowercase and short following clauses stay separate, including
`clause;next clause` without whitespace. Normal language tokenization and other
sentence punctuation remain supported. Stored original source is preserved;
existing saved sentence rows/progress were not rewritten.

| Concert text | Sentences before → after | Longest segment, words, before → after |
| --- | ---: | ---: |
| Der Frühling | 12 → 13 | 38 → 38 |
| Die Veilchen | 12 → 14 | 26 → 14 |
| An Chloë | 1 → 4 | 76 → 39 |
| Das Veilchen | 7 → 8 | 28 → 28 |
| Arianna a Naxos | 43 → 45 | 21 → 21 |
| Monolog des Tasso | 24 → 25 | 40 → 40 |

These counts use body text after the supplied title/byline block. Movement headings
inside a work remain source content. All six input files remained unchanged.

## Next action and verification

Retain current routing and low reasoning while fixing source-bound output
reliability and adding these concrete hint/critic failures as regression cases.
A global high-reasoning switch or a speed-only Dots promotion is unsupported by
this sample. Ultra also needs stronger hint checks; Super VL needs reliable
schema/analysis completion before it can be promoted. Re-evaluate on additional
unseen concert segments after those fixes, with human spot checks for borderline
linguistic judgments.

Final local checks: **216 backend / 38 frontend / 52 Chromium**, plus Ruff, Pyright,
Python compilation, frontend types/build and standalone evaluation-harness lint.
Existing SQLite ResourceWarnings remain. PostgreSQL integration was not rerun.
The development app remains running. Changes remain local and unpublished.

Reproduction uses the existing project environment, shared ledger and original
foreign-text files. Use a fresh output directory; existing rows are deliberately
not rerun automatically. Earlier provider reservations are never erased:

```sh
.venv/bin/python scripts/evaluate_concert_reasoning.py \
  --texts "$CONCERT_TEXTS" --output "$CONCERT_EVALUATION_OUTPUT"
```

The larger-budget follow-up is opt-in with `--profile groq-high-wide --case
arianna-dream --max-output 4096`. `--prepare-only` performs local segmentation;
`--packet-only` builds the anonymous reviewer packet without inference. Model
quality results apply to the recorded prompts, adapters, budgets and this small
three-language sample; they do not establish general rankings.
