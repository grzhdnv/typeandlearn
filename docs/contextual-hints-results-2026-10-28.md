# Fixed-translation contextual-hint prototype — 28 October 2026

This experiment separates contextual hints from sentence translation. The saved, aligned Google full-poem English remains unchanged. It is an isolated workflow prototype, not production integration or linguistic acceptance. The user’s request to leave `matt gedrückt` wording to a German-language expert remains in force.

## What changed

`scripts/prototype_contextual_hints.py` generates only occurrence-indexed hints. Its output schema has no translation field and rejects one if supplied. Exact source coverage and grouping-contract validation run before reconstructing a candidate with the immutable English text. The app’s existing source analyzer and translation critic then review that candidate.

Source analysis runs before generation and receives German/context only, without the fixed English or hints. Generation sees the fallible English reference but is instructed to derive meaning from German. The critic receives the original source, independent source evidence and candidate, with generator explanations and prior verdicts withheld. One semantic hint revision is allowed, with the same source evidence and a fresh critic.

Hint meaning/English, minimal grouping and linked-relation checks are recorded separately from sentence-translation approval. A hint-only pass is not a whole-output acceptance override. V04 retains an external expert gate even if an automated review approves everything. No poem-specific language correction, preferred gloss or production rule was added.

The [frozen plan](contextual-hints-plan-2026-10-28.md) uses all eight previously studied source segments, existing Groq primary and guarded free Ultra fallback. These are regression/prototype tests, not new held-out material. Tasso and Chloë were not submitted in this batch. No new NMT call or exercise generation was performed.

## Important observed limitation

V04’s first critic rejected `matt` → “gently” and requested a faint/limp interpretation. After the one permitted revision to “limp,” the fresh critic rejected that hint and defended “gently.” The contradictory judgments and both candidates are retained. They do not adjudicate the German wording, and the runner does not force consensus or retry to manufacture a pass.

The critic also treated ordinary `an dem Busen` as a necessary multiword unit, despite the explicit minimal-grouping policy and the previous independent grouping finding. Structural coverage and a positive critic verdict do not establish reliable pedagogical grouping.

## Safety, costs and limits

All references are loaded from hash-verified frozen source/alignment artifacts. Saved English remains exactly equal to each original target span. Previous reservations and shared provider-global limits remain intact. A stable new experiment owner identifies this distinct hint batch; it does not rotate to bypass quotas. Limits: 64 provider reservations, 160,000 retained/reserved tokens and 180 seconds per case; one semantic revision, existing bounded SDK schema repair. Paid DeepSeek is blocked.

Partial candidates, reviews and unavailable cases are saved. Resume skips all prior cases, including uncertain ones. Do not delete result files or change directories to replay a failed call. The executed-source snapshot is preserved; post-launch cleanup corrected typing/serialization annotations without changing prompts or the experiment’s semantics.

The previously measured NMT and alignment costs belong to the preceding experiments and are not charged again here. Independent Astra review consumes the harness subscription outside the application ledger. No total end-to-end savings claim is justified until the complete hint/exercise flow and all review costs are measured.

## Verification

Full `npm run check` passes: **246 backend / 38 frontend**, including five new meaningful hint-contract tests, Ruff, Pyright, compilation and frontend check/build. Tests cover immutable translation output, missing/duplicated/out-of-range occurrences, invalid word grouping, separate hint versus full-sentence approval, and withholding the reference from source analysis. Explicit prototype lint passes. Existing SQLite connection ResourceWarnings remain; browser/PostgreSQL suites were not rerun for these isolated evaluation changes. Historical Chromium baseline remains 52.

Personal texts/jobs/progress, production routing/prompts, `.env`, provider limits and prior usage remain untouched. No libraries, dictionaries or models were installed. Work remains local and uncommitted; no push.

## Results

| Case | App hint dimension | Independent meanings | Independent grouping |
| --- | --- | --- | --- |
| V01 | hints_pass | pass | grouping_issue |
| V02 | hints_pass | pass | pass |
| V03 | hints_pass | pass | grouping_issue |
| V04 | hints_rejected | pass_with_uncertainty | grouping_issue |
| V05 | hints_pass | pass | pass |
| V06 | hints_pass | material_defect | grouping_issue |
| V07 | hints_pass | borderline | grouping_issue |
| V08 | hints_pass | pass | pass |

**This prototype is not ready for integration.** Seven cases passed the app’s hint dimension and one was rejected after its single revision. Independent review found one clear material hint defect, five grouping problems, one further borderline meaning case and the preserved expert uncertainty. Only V02, V05 and V08 were clean in both independent meaning and grouping dimensions. All eight final candidates have exact occurrence coverage and unchanged English references.

V06 is a substantive **false acceptance**: the source group `nicht in Acht` received “notice,” while `nahm` received “took.” Every German occurrence was present, yet negation disappeared and the noncontiguous idiom was broken. The full fixed sentence remained correct. The app’s critic nevertheless approved those hints. This finding is independent of the disputed `matt` interpretation.

Grouping changed rather than consistently improving. V08’s old whole-clause grouping is gone, but V01 and V03 now have new excessive groups; V04 has both an ordinary prepositional group and a wish split too finely; V07 retains broad groups and source-language/technical labels. Do not solve this by splitting every group: V06 needs the noncontiguous idiom preserved, and the counterfactual wish can need a construction unit.

Astra reviewed all eight final candidates with identities and app outcomes withheld. It reused its prior source-only notes and retained earlier anonymous-review context; this is independent blind review, **not** a new clean context. The review preserved the user’s explicit expert gate rather than adjudicating `matt`. Original frozen reviews were not modified. Counts are AI-reviewed findings on one repeated poem, not general accuracy estimates or human gold labels.

Nine semantic generations were attempted (one revision), producing eight final-available candidates. The 27 physical calls comprise 10 hint-generation calls including schema repair, eight source-analysis calls and nine critic calls. Every physical response was HTTP 200. Sixteen additional local admission blocks were not upstream provider 429s. Groq: 10 calls / 25,201 tokens; free Ultra: 17 / 53,839 tokens; **79,040 reported tokens**, zero ledger-estimated cost, no new unknown reservations or paid fallback. Total case wall time: **366.422 seconds**. All source-analysis, review, repair and revision usage is included in these totals; harness Astra usage remains outside that ledger.

## Next implementation target

Separate the hint critic from the full sentence translation so a correct reference cannot anchor approval of incorrect glosses. This anchoring is a hypothesis, not a proven cause. Test a source-grounded, hint-only critic against the frozen V06 negative and valid V02/V08 controls; broaden to polarity, auxiliaries, contractions and valid idioms before claiming improvement. The observed controls are regressions, not held-out tests. Keep grouping judgments distinct from material meaning, and retain necessary noncontiguous constructions. Do not add a poem-specific negation patch or automatically overwrite expert-disputed wording.

After that gate, test new hint generation plus independent review and the complete five-exercise path with all costs. Chloë regression and untouched Tasso remain open. The source-specific expert question does not block general critic work, but it continues to block full linguistic acceptance of this poem.

Evidence: [frozen plan](contextual-hints-plan-2026-10-28.md), [results and all attempts](evaluations/contextual-hints-2026-10-28.results.json), [Astra review](evaluations/contextual-hints-2026-10-28.astra-review.json), [coverage checks](evaluations/contextual-hints-2026-10-28.coverage-check.json), [accounting](evaluations/contextual-hints-2026-10-28.accounting.json), [request summary](evaluations/contextual-hints-2026-10-28.request-summary.json), [observed negative](evaluations/contextual-hints-2026-10-28.regression-V06.json), [valid control V02](evaluations/contextual-hints-2026-10-28.regression-V02.json), [valid control V08](evaluations/contextual-hints-2026-10-28.regression-V08.json), [method](evaluations/contextual-hints-2026-10-28.method.json), [manifest](evaluations/contextual-hints-2026-10-28.manifest.json).
