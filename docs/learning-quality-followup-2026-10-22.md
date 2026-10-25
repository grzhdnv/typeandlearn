# Learning-quality follow-up — 22 October 2026

The follow-up addresses general failure classes rather than editing particular
sentences. The earlier [systematic pipeline report](systematic-learning-quality-2026-10-22.md)
is historical; its token-cap blocker is superseded by this authorized test run.

## General changes

- Translate and annotate source-only exercises through the original-text path.
  Preserve the existing bounded generate/review/revise/review cycle and atomic
  publication of all five exercises.
- Supply the exact source-word occurrence list and bind generated hint spellings
  to that vocabulary in the provider schema. Keep independent exact coverage
  validation for repetition, contractions, apostrophes and NFC normalization.
- Derive source evidence in a separate candidate-blind request: each occurrence's
  lemma, grammatical role and contextual contribution; linked grammatical
  relations; and unresolved references. The critic then compares the supplied
  candidate with this source analysis. Evidence remains fallible and does not
  override the source. All analysis usage is charged and logged in the same run.
- Require an independent contextual English reference and language/meaning judgment
  for every supplied hint, alongside full-sentence meaning and multiword-boundary
  audits. A foreign hint is not English merely because the critic can translate it.
  Minimal meaningful chunks remain the rule; there is no arbitrary length cap.
- Separate the common review rules from translation, exercise and metadata rubrics.
  A new exercise may introduce people and situations; literal plausibility, useful
  variation and reading load matter. It need not preserve the original scenario.
- Carry contextual singleton senses as well as multiword expressions into practice
  planning. Prefer manageable main clauses and source-relevant structures rather
  than appending subordinate clauses simply to use more vocabulary.
- Reject source-copied exercises deterministically using normalized word sequences
  from the supplied source/excerpts, independently of the model's opinion. Repair
  remains bounded. This checks the available sample for long source passages.
- Encode single-candidate issue indices as zero and allow a separate hint index.
  Check complete assessments and reject contradictory verdicts. Optional valid
  singleton chunk audits do not invalidate a review.
- Repair a provider's explicit `json_validate_failed` response within the same
  existing SDK repair budget as client-side validation; ordinary bad requests are
  not retried. Preserve reservations when the provider generated output but gave
  no usage. No raw failed generation is echoed in repair messages or stdout.
- Cache reuse now requires policy `semantic-review-v5`, prompt version
  `v9-material-hints`, exact NFC source spelling, context and title. A review-policy
  marker records review, not linguistic certainty. Existing saved texts were not
  regenerated.

## Contrastive reviewer calibration

The frozen [18-variant calibration set](evaluations/learning-review-contrastive-v1.json)
and separate [nine-variant held-out set](evaluations/learning-review-heldout-v1.json)
cover German, French and Italian. The held-out cases were frozen before scoring.
The first set contrasts accurate translations with meaning mutations and copied
source-language hints. The held-out set also tests wrong English hints while the
full translation remains correct.

A clean-context Astra medium review agreed with all provisional labels before the
scoring runs. The labels remain agent-authored and AI-adjudicated, not human gold.
The in-app reviewer received source/context and candidate output, with labels,
mutation names, reference translations and generator rationales withheld.

| Run | Completed / attempted | False accepts | False rejects | Interpretation |
| --- | --- | --- | --- | --- |
| Initial stronger audit | 1 / 2 | 0 | 0 | An extra singleton audit exposed an overly strict review contract. |
| Index-contract iteration | 14 / 15 | 0 | 0 | A hint index was used as the sentence index; unavailable is not a correct verdict. |
| Full first calibration | 18 / 18 | 2 / 12 defective | 0 / 6 valid | Overall English-hint approval missed source-language copies. |
| Per-hint audits, Groq | 18 / 18 | 0 / 12 | 0 / 6 | Promising calibration; subsequent real flow still had provider/schema failures. |
| Scoped review, DeepSeek | 23 / 24 | 0 / 15 | 0 / 8 | One HTTP read timeout; the run was stopped and retained. |
| Complete scoped-review confirmation, DeepSeek | 27 / 27 | 0 / 18 | 0 / 9 | Includes all nine initially held-out variants; no unavailable calls. |
| Candidate-blind source analysis, DeepSeek | 27 / 27 | 0 / 18 | 0 / 9 | Still missed observed defects outside these contrasts. |
| Final expanded regression, DeepSeek | 39 / 39 | **4 / 26** | 0 / 12 | One additional disputed candidate excluded from binary scoring. |

The confirmation calls the production `_review_output` path. Scoring has separate
valid/defective denominators and excludes unavailable results. This small synthetic
sample does not measure broad real-world accuracy, CEFR calibration or exercise
naturalness. It also does not establish equivalence between providers.

## Live flow and independent review

The intermediate scoped-review version completed all six real flows: 12 original
translations and 30 drills persisted across the new and earlier frozen passages.
However, its independent Astra review of the 21 new items returned 7 pass / 14
revise, with 7 major and 12 minor findings. Material findings included a wrong verb
lemma, restriction treated as negation, an invented referent, existential vs
partitive confusion, an auxiliary treated as possession, and an exact source-copy
exercise. Some boundary/wording suggestions were smaller pedagogical judgments.
Passing 27 contrastive cases therefore did **not** establish linguistic acceptance.

This evidence motivated candidate-blind source analysis and direct source-copy
checks rather than editing the reported sentences. Six observed material hint
defects were frozen as an additional negative-only blind regression set; it is
separate from the original contrasts and is not a new held-out sample.

The source-analysis iteration completed five of six flows, but falsely rejected
the newer French passage after its bounded revision, partly by treating a compatible
pronoun choice as contradictory. All three earlier frozen passages completed.
This motivated general ambiguity/materiality guidance and a disputed-label score.

The final DeepSeek calibration completed all 39 candidates without unavailable
calls: 12 valid candidates were accepted; 22 of 26 defective candidates were
rejected; **four observed defects were falsely accepted**. One disputed candidate
was reviewed but excluded from binary scoring. The observed failures are:

- DE-G1: an incorrect source-verb lemma in a grammatical hint.
- FR-O1: restriction misrepresented as negative modality in a hint.
- FR-O2: an invented concrete pronoun referent.
- FR-G1: misleading/oversized construction hints.

The two observed Italian defects were rejected. No valid-candidate false rejection
occurred in this small contrast set. These results expose a substantive limitation:
source evidence and structured explanations do not make the critic reliable.
The passing earlier 27-case result must not be presented as comprehensive accuracy.

A qualified-gloss boundary case received opposite medium-confidence Astra judgments
in two blind reviews. It is explicitly unadjudicated; scorer tests ensure it affects
neither false-accept nor false-reject denominators. Other ambiguity contrasts test
compatible pronouns versus invented named recipients, and contradictory alternatives.

The final immutable-code DeepSeek run completed all three newer passages:

| Language | Saved original translations / drills | HTTP attempts | Seconds | Reading label |
| --- | --- | --- | --- | --- |
| German | 2 / 5 | 30 | 103.59 | A1 |
| French | 2 / 5 | 31 | 112.75 | B1 |
| Italian | 2 / 5 | 30 | 111.83 | Unrated |

All 21 items passed structural checks and fresh repository readback. The three
flows reported 204,035 tokens and an estimated $0.084044. These are technically
completed flows, not independently established linguistic quality. The final
outputs did not receive a new Astra review before the bounded handoff. CEFR remains
provisional, and the Italian passage has no assigned level.

The already-running free Ultra reviewer probe completed all six observed-defect
cases, rejected two and **falsely accepted four** (DE-G1, FR-O2, FR-G1, IT-O1).
It had no valid candidates, so it cannot estimate false-reject behavior. Free
catalog/pricing checks passed and reported cost was zero; no paid fallback was
configured. This negative result does not justify changing the normal reviewer.
The helper's process exit is not a quality verdict: its provenance records
`accepted=false`, and its calibration artifact contains all failures.

At the user's request, work ends after the already-running bounded probes. No
further redesign, model comparison, or new independent review of the final outputs
is launched. Final linguistic acceptance remains open.

## Authorization and accounting

The user authorized lifting free test limits. Only test subprocesses override
`DAILY_TOKEN_LIMIT`, `GROQ_TPM` and `GROQ_TPD`; the normal local app remains at
100,000 daily tokens and Groq 6,400 TPM / 160,000 TPD. The real shared accounting
owner and unknown reservations were retained. No quota reset or owner rotation was
used. Groq subsequently hit its upstream daily limit, which local settings cannot
remove.

The final probes explicitly select DeepSeek with `--allow-paid` under the previously
approved $0.50/day and $5/month caps. There is no automatic provider fallback and
no paid-cap increase. The already-running free Ultra probe additionally lifts only
its test subprocess's local `OPENROUTER_RPD`; free catalog/price validation and
upstream limits remain enforced. API keys, normal routing and the local `.env`
are unchanged.

For this follow-up, successful-call ledger cost estimates total
**$0.437903**. Retained unknown/reserved usage totals **8,538 tokens**
and **$0.004405** estimated/reserved cost. These are kept separate from
returned usage; none were cleared to create more allowance. See the
[scoped accounting](evaluations/quality-followup-final.accounting.json).

Learning storage is temporary SQLite; only dictionary lookup is mocked. All input
is synthetic. Request accounting uses the real persistent governor.

## Verification and evidence

`npm run check`: lint, Pyright, compilation, frontend check/build, **183 backend**
and **35 frontend** tests pass. Explicit Ruff checks for the evaluation scripts
also pass. The latest isolated Chromium suite passes **46/46** with one worker.
An earlier one-worker run had four timing/layout failures; it is not erased by the
successful rerun. Existing SQLite unclosed-connection ResourceWarnings remain.
The synchronized hub project index passes registry lint (61 entries; zero errors).

Evidence includes unsuccessful iterations, not just the successful confirmation.
The [artifact manifest](evaluations/quality-followup-2026-10-22.manifest.json)
records source paths and hashes. Calibration labels, blind Astra adjudications,
raw model verdicts, partial generation outputs and provenance are retained under
`docs/evaluations/`. The prior German-only independent review predates the final
changes and is retained as diagnosis, not final acceptance.

Two evaluation-helper limitations remain: OpenRouter preflight still estimates
19 minimum requests per complete case, while the source-analysis path requires
at least 26; actual per-attempt governor accounting remains enforced. The evaluator's
optional `--limit` accepts only 1..18 despite larger datasets; omitting it runs the
whole dataset. Neither was changed after the user's bounded-handoff instruction.

Native macOS accent selection, real-provider Logs UI and protected staging remain
separate open gates. Changes remain uncommitted and unpublished.
