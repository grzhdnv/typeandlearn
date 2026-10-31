# Das Veilchen translation evaluation — 25 October 2026

## Decision and frozen inputs

Compare Azure standard Translator, Google Basic v2 explicitly `model=nmt`, and the current Groq-low/free-Ultra pipeline. Do not promote a provider or change application routing from a single poem. Sentence meaning and contextual hint quality are separate acceptance gates.

Mikhail selected Das Veilchen and confirmed Azure F0 and Google NMT credit/quota configuration on 25 October. Source is the exact previously supplied concert file, copied byte-for-byte into `tests/fixtures/concert/das-veilchen.txt`: SHA-256 `e14e1e1aa5618c23963ead234583edcb48f8fa8af0673b35f343e642e3003d3f`. It includes the Mozart ending. It is not a reconstruction from a published edition. Source text is public-domain Goethe/Mozart; this test copies no modern English translation. The original remains in the hub's `outputs/typeandlearn-concert-texts-2026-10-23/`.

Use the actual production preprocessor on the body after its title/byline. Preserve all eight resulting segments, elisions, semicolon, punctuation and repetitions. V01 is a previously tested regression, not held out. V02–V08 have not been observed in the retained evaluation outputs, but make no general training-contamination claim. Tasso is excluded and reserved for later held-out testing; Chloë's archived failure remains a separate regression requirement.

## Conditions

- Azure/Google sentence-only: send the identical eight source strings in one array per provider. Array membership does not establish shared context.
- Azure/Google full text: one additional request/provider containing the complete body. This tests discourse context separately; do not automatically align or score arbitrary output sentences against source segment IDs.
- Current-pipeline baseline: generate and annotate all eight segments through the unchanged production generation/source-analysis/review/bounded-revision workflow, with the full poem as context. Existing Groq primary and free Ultra fallback only; paid DeepSeek is deliberately excluded from this evaluation. Record the actual model per result. This is a product-workflow comparison with different context support, not a controlled model ranking.
- Preserve old V01 output as historical evidence with its original context/version. Do not substitute it for fresh results or compare its latency to today's calls.

Freeze source-only reference notes below before inference. Neither reference notes nor known failure labels are sent to generators or application critics. Keep provider identities, costs, latency and application verdicts out of any future independent-review packet. Coordinator inspection is useful but cannot be described as blind or independent. Independent Astra review and Mikhail's human spot checks remain required before selecting a pipeline.

## Source-only reference notes (frozen before this run)

| Case | Meaning that must survive | Specific traps |
| --- | --- | --- |
| V01 | A violet stood in the meadow, bowed inward/on itself and unnoticed. | Personified inward bowing is defensible; do not invent a physical disability or change the subject. Awkward English alone is not a material meaning error. |
| V02 | It was a dear/charming/lovely little violet. | `herzigs` describes charm/endearment, not literal heart anatomy. |
| V03 | A young shepherdess came along the meadow singing, with light steps and a cheerful disposition. | `ein’` is elided feminine `eine`; `Sinn` means mood/disposition here. Preserve who sings and moves. |
| V04 | The violet wishes it were the most beautiful flower, briefly, until the beloved picked it and pressed it languidly/faint against her breast. | Counterfactual wish, not an assertion of being most beautiful. `abgepflückt` and `gedrückt` belong to the imagined picking/pressing; `Busen` means breast/bosom. `matt` permits qualified ambiguity about faintness; do not force a unique attachment without evidence. |
| V05 | If only for a quarter of an hour. | Fifteen minutes, not a quarter hour on a clock; preserve continuation of the wish despite segmentation. |
| V06 | The girl came, failed to notice/pay heed to the violet, and trampled it to death. | `in Acht nehmen` in this context is noticing/heeding. Do not invert the negation or make the violet trample the girl. |
| V07 | The violet sank and died yet rejoiced: even if it dies, at least it dies through her/at her feet. | Violet is the speaker of `ich`, girl is `sie/ihren`; `durch sie` expresses agency/cause, not physical movement through her. Preserve concessive consolation. |
| V08 | The poor violet; it was a dear/charming little violet. | `arm` is pitiable here, not bodily arm or financial poverty. Preserve the closing narration/repetition. |

These are coordinator-authored provisional semantic notes, not human gold labels. Allow defensible paraphrase and ambiguity. Do not enforce a single English reference string.

## Scoring and pass criteria

Per available segment, record sentence meaning as pass / clear material defect / borderline, with a quoted source and output span and rationale. Record hint meaning, exact occurrence coverage, contextual senses and minimal useful grouping separately for the LLM arm. NMT has no word hints: mark them not supplied, never as passes. Technical unavailability is its own count and is excluded from linguistic denominators. Preserve both counts; unavailable output prevents complete workflow acceptance.

To advance a candidate architecture, require 8/8 usable sentence outputs, zero clear material semantic defects, no unresolved material ambiguity, and no regression on V01. A clean poem run is only a provisional gate: Chloë, untouched Tasso, valid/defective critic controls, blind review and human spot checks remain before choosing a pipeline. Any architecture using hints must also pass complete occurrence coverage and zero material hint errors. A better sentence translator alone does not resolve hint acceptance. Five-exercise generation and annotation are outside this first comparison and must have a separate complete acceptance run.

## Hard usage bounds and accounting

- Two requests per NMT provider, no retries: eight-segment batch and full poem. At most 3,000 source Unicode code points/provider, reserved durably before dispatch. A timeout retains its reservation and blocks automatic replay. Prior setup probes used 30 characters/provider outside this run.
- Baseline: at most 64 physical provider reservations and 160,000 retained/reserved tokens for the stable owner `translation-nmt-2026-10-25`. Production shared provider limits, unknown reservations, paid caps and accounting remain intact. Never rotate owners or clear usage to finish. A 180-second bound applies per segment. Do not tune prompts or regenerate selected failures during this run.
- No paid fallback; no dictionaries, model downloads, production integration, new application jobs or changes to saved texts/progress.
- Store NMT usage in a separate run ledger because the current governor supports Groq/OpenRouter/DeepSeek token accounting only. Include dispatch reservation, returned HTTP status, elapsed seconds, source characters, errors and outputs. Do not label reserved usage as confirmed billing. Preserve actual LLM source-analysis, reviewer and repair costs, including unknown calls.
- This run does not measure an NMT-plus-hint architecture: add its complete annotation/review cost in a later test before claiming end-to-end savings. Single serial timings do not establish production latency percentiles.

## Reproduction

Prepare without network: `.venv/bin/python scripts/evaluate_translation_nmt.py --source tests/fixtures/concert/das-veilchen.txt --output /private/tmp/typeandlearn-translation-2026-10-25/run`.

Live only after confirming actual resource billing/quota settings: append `--live --billing-confirmed --baseline`. Existing ignored `.env` supplies credentials; keys must never enter outputs or source. Completed/uncertain NMT conditions are never resent on resume. Keep one output directory and one process. Application routing/configuration is unchanged.

## Provider documentation checked 25 October

- [Azure Translate request contract](https://learn.microsoft.com/en-us/azure/ai-services/translator/text-translation/reference/v3/translate): explicit German-to-English, plain text, default standard/general model.
- [Google Translate text](https://docs.cloud.google.com/translate/docs/translate-text): API edition and model are separate; explicitly request NMT.
- [Google pricing](https://cloud.google.com/products/translate/pricing): NMT first 500,000 characters/month covered by recurring credit; account-specific remaining allowance is user-confirmed, not API-verified here.
- [Google quotas](https://docs.cloud.google.com/translate/quotas): usage quotas provide limits. [Alerts-only budgets](https://docs.cloud.google.com/billing/docs/how-to/budgets) alone are not a spending stop.
- [Microsoft Translator FAQ](https://www.microsoft.com/en-us/translator/business/faq/): F0 stops at its monthly free character allowance; actual F0 selection is user-confirmed.
