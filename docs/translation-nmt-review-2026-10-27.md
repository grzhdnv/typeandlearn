# Blind translation review and alignment prototype — 27 October 2026

The independent review supports further work on Google’s full-poem translation, with one unresolved poetic nuance. The exact-quotation alignment prototype preserves that translation and correctly maps all eight source segments. This is an isolated experiment, not production integration or complete linguistic acceptance. Mikhail explicitly left the disputed wording for a German-language expert.

## Blind review

A fresh GPT-6 Astra context first read only the original German fixture and froze its own source-only notes. It then reviewed 26 anonymous sentence candidates and eight anonymous hint sets, without provider/model identities, app verdicts, timing, previous assessments or generator rationales. Identity mapping was joined by the coordinator after verdicts were frozen. No new translation calls were required for this main review.

The old hint packet retained grouping `reason` fields despite the earlier report’s rationale-free description. The actual reviewer copy removes those explanations; frozen originals remain intact. This corrects the review-input contract without changing candidates.

| Segment condition | Pass | Clear material defect | Borderline | Workflow completion |
| --- | ---: | ---: | ---: | --- |
| Azure sentence-only | 5 | 1 | 2 | 8/8 translation outputs |
| Google sentence-only | 6 | 1 | 1 | 8/8 translation outputs |
| Current pipeline accepted outputs | 6 | 0 | 0 | 6/8 full workflows |
| Current pipeline unaccepted diagnostics | 1 | 1 | 0 | Excluded from completed workflows |

Document-level verdicts are separate: **Azure full poem: clear material defects; Google full poem: borderline**. Google’s coherent full-poem output retains directional movement, narrative, death and consolation. Its `matt gedrückt` → “pressed me gently” loses or weakens faintness/languor. This nuance prevents an unconditional pass under the frozen acceptance criteria. Google’s sentence-only `Daher` → “from here” is a clear directional defect in Astra’s judgment.

Astra qualifies the earlier coordinator’s pronoun claims: feminine personification can make “She sank” defensible but confusing, while singular “they/them/their” can refer to the shepherdess. These are referent ambiguities, not automatic number errors. Azure’s full-poem failure instead rests on direction/embrace errors and `freut’ sich noch` → “rejoiced even more,” among other localized problems. Preserve these qualifications rather than repeating the earlier stronger pronoun labels.

All eight hint sets cover the source occurrences exactly. The coordinator independently verified case-sensitive production-token counts, preserving apostrophe normalization and repeated occurrences. Coverage does not prove teaching quality: three of the six accepted outputs have excessive grouping, and one has borderline contextual specificity. Including the two unaccepted diagnostic candidates, four of eight sets have grouping issues. Examples include ordinary `an dem Busen`, a verb plus its ordinary object, and the complete closing clause grouped as single hints. The rejected V03 diagnostic has a clear directional hint defect; rejected V07 has a passing sentence but borderline hints and grouping problems. Do not count either as an accepted workflow or assume its rejection was solely a semantic false rejection.

## Human decision

Mikhail’s instruction: **“Leave the wording for a German-language expert.”** No final gloss for `matt gedrückt` was selected or patched. The reviewer also notes possible human checks for poetic tense and pronoun choices. AI verdicts remain AI evidence, not human gold labels. Expert review is a real remaining acceptance gate.

## Two alignment experiments

1. **HTML IDs: structure passed, contextual goal failed.** One Google Basic v2 NMT request wrapped the eight original segments in HTML divs carrying IDs. All IDs survived, with strict checks against missing, duplicated, nested or unmapped output. However V03 reverted to “from here, from here,” exactly the problematic sentence-only wording. Preserved HTML structure does not demonstrate shared discourse context. This variant is not the selected prototype.
2. **Fixed plain-text translation plus exact quotations: 8/8 mappings passed.** The saved Google full-poem English was kept immutable. A Groq alignment request assigned exact contiguous quotations to the eight source IDs. Deterministic checks reject rewritten text, gaps containing words, duplication, reordering, missing IDs and boundaries inside words. Each output retains offsets into the original English; every non-whitespace character is assigned. Multi-paragraph V07 stays together.

Astra separately reviewed all eight opaque source/target assignments and passed every boundary, keeping the pre-existing `matt` concern separate. Its final turn hit the subscription limit after saving the complete JSON. The coordinator verified all eight IDs/verdicts and that the frozen main review was unchanged. No missing judgment was inferred or supplied by the coordinator.

Exact quotations prevent target rewriting but cannot by themselves prove semantic assignment; this is why the independent boundary review matters. One poem is not a broad alignment benchmark. The prototype does not generate new contextual hints, modify saved practice rows, or integrate Google into the application. A full translation + alignment + hints + critic + exercise flow and its complete costs remain unmeasured.

## Usage and verification

- HTML probe: **one physical Google HTTP 200 request**, 830 conservatively reserved code points including markup (663 visible source-text code points), 0.454 seconds. Actual billable character accounting may exclude markup. The prior confirmed NMT billing/quota setup was retained. No retries or new Azure calls.
- Plain alignment: **one physical Groq request, 1,360 reported tokens, zero ledger-estimated cost**, 2.260 seconds including preflight/overhead. Its stable experiment owner uses the existing shared governor, bounded at eight reservations and 30,000 tokens; no paid fallback. This owner identifies a distinct alignment experiment and does not reset or bypass provider-global usage.
- Astra reviews use the harness subscription and are not included in the application’s token/cost ledger. No claim of zero total review cost is made.
- **Full `npm run check` passes: 241 backend / 38 frontend**, Ruff, Pyright, compilation, frontend checks and build. Nine new offline tests cover both alignment methods, including Unicode/entities, reordered IDs, missing/duplicated/unsafe HTML, changed/omitted/reordered target spans and exact offsets. Explicit prototype-script lint passes. Existing SQLite unclosed-connection warnings remain. Browser/PostgreSQL were not rerun for these isolated evaluation scripts; the historical Chromium baseline remains 52.
- Personal texts, jobs, progress, production prompts/routing, `.env`, old reservations and provider limits are untouched. Tasso remains unsubmitted. No dictionaries, dependencies or models were installed. No commit or push.

## Next work

Keep the exact-quotation approach as the isolated alignment candidate. Obtain the German-language expert’s wording review; then test separately generated contextual hints against the fixed NMT translation, with strict coverage, smaller grouping and fresh semantic review. Preserve necessary constructions rather than deterministically splitting all phrases. Validate complete costs and the five-exercise flow; use Chloë’s frozen defects and untouched Tasso under a newly bounded evaluation. Do not switch the app on this single-poem result.

Reproduce preparation only:

```sh
.venv/bin/python scripts/prototype_nmt_alignment.py --output /private/tmp/typeandlearn-alignment-2026-10-27/run
.venv/bin/python scripts/prototype_nmt_plain_alignment.py --output /private/tmp/typeandlearn-alignment-2026-10-27/run
```

Live invocations are explicitly opt-in. Existing result files are exclusive reservations: do not delete them or choose a new directory just to replay an uncertain call.

Evidence: [source-only notes](evaluations/translation-nmt-2026-10-27.source-notes.json), [blind review](evaluations/translation-nmt-2026-10-27.review.json), [method and user decision](evaluations/translation-nmt-2026-10-27.method.json), [HTML result](evaluations/translation-nmt-2026-10-27.result.json), [fixed-text alignment](evaluations/translation-nmt-2026-10-27.plain-result.json), [independent alignment review](evaluations/translation-nmt-2026-10-27.alignment-review.json), [coverage check](evaluations/translation-nmt-2026-10-27.coverage-check.json), [manifest](evaluations/translation-nmt-2026-10-27.manifest.json).

Contract references checked for this experiment: [Google Basic v2 translate, `format=html` and explicit NMT](https://docs.cloud.google.com/translate/docs/reference/rest/v2/translate), [translation guide on retaining HTML tags to the extent possible](https://docs.cloud.google.com/translate/docs/translate-text). A tag-preservation contract is not a guarantee of linguistic equivalence to untagged full-text translation.
