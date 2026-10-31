# Das Veilchen comparison — 25 October 2026

Google NMT's full-poem output is a promising sentence-translation candidate on this sample. Azure made clear directional and reference errors. This is a preliminary coordinator inspection, not blind Astra review or human linguistic acceptance. No production provider or pipeline was changed.

## Exact input and conditions

Mikhail selected the original `04 - Das Veilchen.txt` and supplied its hub location. Its SHA-256 matches the prior evaluation exactly: `e14e1e1aa5618c23963ead234583edcb48f8fa8af0673b35f343e642e3003d3f`. A byte-identical copy is now saved at `tests/fixtures/concert/das-veilchen.txt`, including title/byline and Mozart's closing lines. The metadata header was removed only in the derived evaluation input. Production preprocessing yields eight segments.

The [specification](translation-nmt-evaluation-2026-10-25.md), source-only notes, success criteria and hard limits were saved before inference. V01 was tested earlier and is explicitly a regression; this is not an untouched eight-case held-out benchmark. Tasso was not submitted.

Azure standard Translator and Google Basic v2 `model=nmt` each received the same eight standalone segments in one batch, then the complete poem in a second separate request. A batch does not prove shared context. The existing production Groq-low/free-Ultra generation, source-analysis, semantic review and bounded revision path received the same segments with the complete poem as context. Paid fallback was excluded. These are different workflow conditions, not a pure model ranking.

## Concrete observations before independent review

- Azure sentence V03 renders directional `Daher` as “therefore” and produces “the meadow here.” Its full-poem condition repeats “Therefore, therefore.” This adds causal meaning and loses coherent motion along the meadow.
- Azure sentence V07 begins “She sank and died,” changing the violet's referent. Full-poem Azure instead says “Through them, through them, At their feet,” losing the singular shepherdess. Supplying the whole poem did not eliminate these defects.
- Google sentence V03 says “from here, from here”; its full-poem output instead uses “Along, along, Across the meadow.” The full-poem condition preserves the young shepherdess, wish to be picked, quarter-hour duration, trampling and consolation in dying through her/at her feet.
- Google's “gently/softly” for `matt` and the English treatment of `Gebückt in sich und unbekannt` merit human review. Do not turn debatable poetic wording into a certain semantic error or declare the Google output gold.
- The existing pipeline rejected V03 after its bounded semantic revision. Retained request evidence includes both an intermediate usable sentence candidate and a final candidate containing “therefore, therefore.” Rejection here is a workflow outcome; intermediate candidates are diagnostic evidence, not published acceptance.
- NMT supplies no contextual word hints. Its sentence outputs cannot establish hint coverage, correct senses or construction grouping. The current pipeline's accepted hints and rejected final candidates are retained separately for review.

## Review and next decision

Anonymous sentence and hint packets are prepared with a separate identity mapping. They contain no provider/model identity, timings, application verdicts or generator rationales. The coordinator has inspected identified outputs and cannot claim to have performed a blind independent review. Independent Astra review and Mikhail's human spot checks remain pending.

The next experiment should investigate Google NMT with discourse context, stable alignment to all eight original practice segments, and separately evaluated contextual hints. A whole-poem translation cannot simply replace per-sentence rows: its English sentence/paragraph boundaries may differ. The segmented Google condition's direction wording is evidence that context must be tested explicitly.

Do not select a production architecture yet. Require the frozen poem criteria, Chloë's known failure regression, untouched Tasso, broader valid/defective critic controls and a full five-exercise annotation run before claiming linguistic acceptance. Evaluate lexical caching separately; this run does not measure dictionary savings or the complete cost of an NMT-plus-hint pipeline.

## Reproducibility and safety

The opt-in runner is `scripts/evaluate_translation_nmt.py`; preparation is offline by default. Four new offline checks cover source integrity/segmentation and character bound, explicit provider contracts, key-free URLs and safe HTTP error output. The complete project `npm run check` passes, including Ruff, Pyright, backend tests/compilation, frontend check/build and 38 frontend tests. Explicit lint of the new evaluation script passes. Existing SQLite connection ResourceWarnings remain; no browser or PostgreSQL suite was rerun for this evaluation-only addition. Earlier 52 Chromium checks remain the historical browser baseline.

The original source, saved application texts, jobs and practice progress were not modified. No routing/configuration, dictionary installation, model download or production integration occurred. Changes are local; no commit or push was requested.

See the [specification](translation-nmt-evaluation-2026-10-25.md) for primary provider documentation and frozen limits. Known setup probes used 30 source characters/provider before this run and remain separate from its ledger.

## Completion and accounting

| Condition | Completed outputs | Scope |
| --- | --- | --- |
| Azure NMT | 8/8 segments + 1/1 full poem | Sentence translation only |
| Google NMT | 8/8 segments + 1/1 full poem | Sentence translation only |
| Current free-only pipeline | 6/8 accepted segments | Translation, hints, source analysis, review and bounded revision |

The two unavailable current-pipeline cases were V03 (`LearningQualityError`, 89.702 s) and V07 (`UnexpectedModelBehavior`, 135.883 s). Available final generated candidates for both are preserved as unaccepted diagnostics, not accepted outputs. Total baseline case wall time was 509.326 seconds; individual cases ranged from 20.275 to 135.883 seconds.

NMT made **four physical calls**, all HTTP 200: 663 segmented source characters plus 671 full-text characters = **1,334 per provider** (2,668 across both). These are code-point counts and successful dispatch records; account billing/remaining credit was user-confirmed, not independently queried. Prior 30-character connectivity probes remain separate.

The baseline made **34 physical calls**, all HTTP 200: Groq 14 / 30,547 tokens; free Ultra 20 / 70,984 tokens; **101,531 total reported tokens**, zero ledger-estimated cost, no new unknown reservations and no paid fallback. Seventeen additional local admission blocks appear as HTTP 429 in audit logs; they were not physical provider HTTP 429s. All earlier unknown reservations remain intact. No ledger reset, owner rotation or provider-limit increase was used.

There are **26 anonymous sentence candidates**: 16 segmented NMT, two full-poem NMT, six accepted current-pipeline and two unaccepted current-pipeline diagnostics. Eight hint candidates correspond to six accepted and two unaccepted outputs. Unaccepted diagnostics must remain excluded from workflow-completion counts. Blind independent review has not been performed.

Evidence: [source](evaluations/translation-nmt-2026-10-25.source.json), [results](evaluations/translation-nmt-2026-10-25.results.json), [LLM accounting](evaluations/translation-nmt-2026-10-25.accounting.json), [request evidence](evaluations/translation-nmt-2026-10-25.request-evidence.json), [anonymous sentences](evaluations/translation-nmt-2026-10-25.blind-sentences.json), [anonymous hints](evaluations/translation-nmt-2026-10-25.blind-hints.json), [identity mapping — withhold from reviewer](evaluations/translation-nmt-2026-10-25.blind-mapping.json), [manifest](evaluations/translation-nmt-2026-10-25.manifest.json).
