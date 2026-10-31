# Source-grounded hint critic — 31 October 2026

**The isolated critic is implemented and live-tested, but fails its acceptance gate.** Both arms detected all five material-negative controls. The hint-only arm also rejected three of six valid controls; the same critic with a sentence reference rejected one. These are results on frozen development labels, not human-gold accuracy estimates. Do not integrate or claim that withholding the reference improves reliability.

| Measure | Hint only | With reference |
| --- | --- | --- |
| Material-negative controls detected | 5/5 | 5/5 |
| Valid controls accepted | 3/6 | 5/6 |
| False acceptances | 0 | 0 |
| False rejections | 3 | 1 |
| Unavailable / unknown logical outcomes | 0 | 0 |

## What changed

`scripts/prototype_hint_critic.py` supplies a genuine hint-only audit contract with no translation verdict or approval field. Required map keys enforce assessments of every hint and supplied source relation. Local acceptance distinguishes contextual meaning, grouping, uncertainty and unavailability. A correct sentence cannot compensate for incorrect hints in that contract.

Allowlist serialization withholds expected labels, case IDs, provenance, provider identities, generator reasons, previous verdicts and the source analyzer's whole-sentence English paraphrase. Critics receive source/context, exact occurrence-linked hints and fallible word/relation evidence; the comparison arm adds only the fixed sentence reference. Evidence necessarily contains English semantic information, so this is not an evidence-free critic. Both arms must also inspect relations missed by the analyzer.

The [frozen plan](hint-critic-plan-2026-10-31.md) uses the observed V06 negative, V02/V08 valid controls and four authored positive/negative pairs for polarity, auxiliaries, contractions and a noncontiguous separable verb. Eleven candidates share seven distinct source analyses, with 22 fresh critic runs and alternating arm order. Source analysis receives German/context without candidates or references. No semantic revision, hint regeneration, NMT or exercises were run.

## Failures that prevent acceptance

- **V06:** both arms detect missing negation. Their explanations also contain unsupported claims and confuse source-occurrence positions with hint-list positions. For example, hint-only relation review claims a verb hint was omitted even though the payload correctly links it; the reference arm incorrectly says the source lacks the contrast supplied by `aber`. A complete keyed audit does not guarantee sound addressing or reasoning.
- **V02:** hint-only rejects the affectionate “dear little” for `herzigs`, contradicting the frozen valid label that accepts affectionate coloration. The reference arm accepts it. This is a false rejection relative to the prior AI-reviewed label, not a new expert adjudication.
- **Valid contraction:** hint-only rejects `hab's gesehen` → “have seen it,” wrongly claiming the object is absent. Source evidence explicitly expands `hab's` as `habe + es` but also describes the object as elided, and the critic follows that misleading description. The reference arm accepts the valid hint. Fallible evidence remains a source of error.
- **Valid noncontiguous verb:** both arms reject `[ruft, an]` → “calls,” although both source occurrences are linked. One claims the particle is omitted; the other demands an explicit “by phone” gloss. This fails the authored valid-control gate. Fixing addressing alone will not resolve overstrict judgment.

V08, valid polarity and valid perfect auxiliary controls pass both arms. All four authored material-negative pairs and V06 are rejected for material meaning in both arms. Raw uncertainty flags are retained even where a material defect determines rejection.

The different routing matters: all three hint-only valid-control rejections used Groq; the reference-arm valid controls used free Ultra. This small fallback-confounded batch cannot isolate a causal reference effect or rank models. The earlier reference-anchoring hypothesis remains unproven. The [coordinator inspection](evaluations/hint-critic-2026-10-31.run/coordinator-review.json) is unblinded and is **not independent linguistic review**; an anonymous candidate packet is saved for that separate gate.

## Execution and accounting

Automatic approval review blocked the first launch before execution. The user then explicitly approved sending the frozen payload to Groq/OpenRouter with paid fallback blocked; the approved batch completed. The [authorization record](evaluations/hint-critic-2026-10-31.run/authorization.json) preserves that sequence. No approval remains pending.

The canonical run directory, stable owner, exclusive lock, 64-reservation / 160,000-token ceiling and existing provider-global limits remain. Resume skips all started requests, including unknown outcomes. No prior usage or reservation was cleared. The initial 35 earlier unknown/reserved records were preserved.

There were **31 physical HTTP 200 calls**: seven source analyses and 24 critic calls, including two extra calls for format repair. Groq: 15 calls / 30,320 reported tokens; free Ultra: 16 / 32,483. Total **62,803 reported tokens**, **61,779 retained ledger tokens** after Groq cached-input accounting, zero app-ledger estimated cost, no new unknown reservations and no paid fallback. Fifteen additional local admission blocks were not upstream 429 responses. Sum of logical-call wall times: 360.741 seconds. No independent-review subscription usage was incurred in this session, and no end-to-end pipeline cost saving is established.

## Verification and next task

Full `npm run check` passes: **255 backend / 38 frontend**, Ruff, Pyright, compilation and frontend build. Explicit prototype lint/types pass. Nine new tests include complete simulated execution of seven source analyses and 22 reviews, input isolation, complete audits, unknown-outcome resume without replay, and paid/budget blocks. Earlier 25/27/28 October manifests still verify: 16 + 18 + 19 files. Existing SQLite ResourceWarnings remain; browser/PostgreSQL were not rerun for isolated script additions.

Next: give candidate hints and source relations explicit stable IDs, test source-versus-hint addressing when their counts differ, and design a separately frozen comparison that distinguishes material omissions from stylistic expansion and checks contradictory contraction evidence. Use valid controls and independent linguistic review; preserve this batch unchanged. Do not patch poem-specific glosses or rerun these inputs to manufacture acceptance. The expert `matt` gate, five exercises, Chloë, untouched Tasso and production acceptance remain open.

Production prompts/routing, personal texts/jobs/progress, credentials, dependencies and provider limits are unchanged. The app health endpoint was unavailable before the run; the isolated runner needs no app server and no restart was performed. All work is local and uncommitted; no push.

Evidence: [results](evaluations/hint-critic-2026-10-31.run/results.json), [summary and comparison](evaluations/hint-critic-2026-10-31.run/summary.json), [physical-call ledger](evaluations/hint-critic-2026-10-31.run/accounting.json), [transport evidence](evaluations/hint-critic-2026-10-31.run/request-evidence.json), [frozen inputs](evaluations/hint-critic-2026-10-31.run/packet.json), [separate labels](evaluations/hint-critic-2026-10-31.run/expectations.json), [anonymous candidates](evaluations/hint-critic-2026-10-31.run/blind-candidates.json), [artifact hashes](evaluations/hint-critic-2026-10-31.run/manifest.json).
