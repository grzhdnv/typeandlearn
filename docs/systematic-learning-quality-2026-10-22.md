> Historical report. The authorized quota override, later implementation and
> completed bounded tests are documented in
> [the follow-up](learning-quality-followup-2026-10-22.md). Preserve these earlier
> failures; the token-cap blocker below is superseded, not linguistic acceptance.

# Systematic learning-quality changes — 22 October 2026

The change addresses generation and acceptance across supported languages. There
are no production phrase lists, example-specific translations or automatic edits
to existing personal texts.

## Generation, review and persistence

- Translation and exercise prompts derive contextual meaning before producing
  English and minimal meaningful hints. They preserve person/reference, polarity,
  tense/modality, quantity/units and temporal relationships. A meaningful chunk can
  contain any necessary number of source words, including discontinuous parts.
- Exercises receive source excerpts, the text's reading level and contextual
  multiword lexical units. A source-only drafting stage selects useful targets
  and reviews naturalness, diversity and difficulty. Each of the five approved
  sources then uses the same independently executed translation/hint review path
  as original text. The generator no longer invents and annotates a whole set in
  one response. An annotation failure cannot publish a partial set. Duplicate
  exercise comparisons use NFC, case folding and whitespace normalization.
- Metadata uses beginning/middle/end samples for longer sources and broad reading
  descriptors. Insufficient evidence can produce Unrated. These are approximate
  reading estimates, not externally calibrated proficiency labels. See the
  [Council of Europe reading assessment guidance](https://www.coe.int/en/web/common-european-framework-reference-languages/reading-comprehension)
  and [CEFR descriptors](https://www.coe.int/en/web/common-european-framework-reference-languages/cefr-descriptors).
- Each structurally valid metadata, translation or exercise candidate receives a
  separate fresh-context review before acceptance. The reviewer sees the original
  task inputs and candidate, but no generator chunk rationales or earlier feedback.
  It checks semantic accuracy, contextual hints, reasonable difficulty and natural
  exercises. Subjective preferences/uncertainties do not block acceptance.
- One complete semantic revision is allowed, followed by another fresh review.
  Repeated material rejection stops enrichment with a safe, actionable explanation.
  Existing structural repair/fallback rules remain bounded. A semantic rejection
  itself does not trigger paid fallback. Transport failures retain existing routing.
- All generation, structural repair, critique and revision calls pass through the
  shared quotas, transport logs and usage accounting. Calls in one semantic cycle
  share a run ID. Successful usage includes reviews and rejected candidates.
  Successful metadata/translation tasks require two calls; a semantic revision
  requires four. A successful exercise set requires twelve calls: drafting/review
  plus five translation/review pairs, before bounded structural/provider retries.
  Calls share a logical run ID and combined usage. Latency/token use increase;
  the existing conservative request reservations can stop a stage before dispatch.
- Reviewed cache entries carry policy semantic-review-v1; older entries miss even
  if an explicit old prompt-version setting is retained. New translation keys bind
  exact NFC source spelling/case, previous-sentence context and title. Prompt/cache
  default is v5-reviewed-learning. Existing saved material remains readable and is
  not retroactively certified or regenerated. No database migration is needed.
- A review failure preserves saved translations/drills and source text; retries
  retain completed work. The critic uses configured provider routing, so a separate
  call does not guarantee an independent model or freedom from correlated errors.

## Verification

Full isolated npm run check passes: Ruff, Pyright, Python compilation, **158 backend
and 35 frontend tests**, frontend type check/build. Chromium: **46/46**. Existing
SQLite unclosed-connection ResourceWarnings remain; no unrelated cleanup applied.

New regressions cover bounded semantic revision/rejection, inconsistent verdicts,
invalid item references, nonblocking uncertainty, hidden generator justifications,
combined usage/shared run IDs, context-sensitive Unicode cache keys, rejection of
unreviewed caches, representative metadata sampling and HTTP-level preservation
of previously saved originals/drills after quality failure. Mocked review tests
prove control flow and persistence; they do not establish linguistic quality.

## Live multilingual evaluation

The available evidence does **not** establish final linguistic acceptance. Sources
are synthetic; storage is isolated; the real shared ledger and existing caps apply.
The previously used free MiniMax model was absent from the current catalog and
preflight stopped before inference. Available, previously tested free Ultra/Dots
were selected explicitly for experiments; application provider defaults were not
changed. A final draft-stage probe used the configured Groq model with no fallback.
Provider changes and the practice redesign prevent a controlled before/after claim.

| Run | Result | Scope |
| --- | --- | --- |
| New German/French/Italian inputs, Ultra | All six source translations persisted; German/French combined exercise generation rejected; Italian practice request interrupted and its reservation retained | Exploratory, before source-only drafting redesign |
| Frozen German, Dots | Two original translations persisted; combined exercise output rejected after repair | Exploratory, before source-only drafting redesign |
| Frozen German, Groq staged practice | Source-only draft generated; reviewer flagged difficulty; revision blocked before dispatch | Final staged design, annotations/storage not reached |

The combined-output failures motivated the general drafting/annotation separation.
They are retained as failure evidence, not reclassified as accepted exercises.
The opt-in evaluator now saves partial persisted results on failure, returns a
nonzero status for failed acceptance, scopes accounting to the requested model,
and provides frozen/new-input selection. It preflights at least 19 calls per
2-sentence case under the staged path, before repairs/revisions.

This session reserved **39 provider calls: 38 returned HTTP 200**, **49,892 returned
tokens**, **$0 reported cost**. One interrupted Ultra request retains **7,398 tokens**
as unconfirmed. The evaluation owner's prior unknown reservation of 4,371 tokens
also remains. At the final block the owner had 84,462 used and 11,769 pending
against a 100,000-token limit; a 5,544-token revision reservation did not fit.
No limits were raised and no reservations/owner IDs were reset to keep testing.

## Independent Astra medium review

A fresh, ephemeral CLI review assessed **23 items**, using the same four-dimension
rubric as prior reviews, with no previous findings or provider identities supplied.
No tools were called; packet hashes are unchanged and all IDs appear exactly once.
These are AI peer findings, not native-speaker gold labels. Five final-stage drafts
were explicitly unannotated and assessed only for naturalness, difficulty and fit.

| Supplied items | Pass / revise | Raw major findings |
| --- | --- | --- |
| Six new source translations/hints (Ultra) | 2 / 4 | 4 |
| Two frozen source translations/hints (Dots) | 0 / 2 | 4 |
| Ten rejected combined-output exercises, before redesign | 3 / 7 | 4 |
| Five final source-only drafts (Groq) | 3 / 2 | 0 |

Overall: **8 pass / 15 revise**, with **12 major and 15 minor** findings. The critic
had approved some source hints that the independent reviewer found misleading:
restriction interpreted as negation, clitic/auxiliary person or meaning errors,
and hints copied in the source language. The in-app fresh-context critic therefore
has demonstrated false negatives. A policy marker means the configured review ran;
it is not a guarantee that the content is correct. Do not report this as resolved
linguistic quality or deploy it as an expert-validated teaching gate.

The final draft review agrees that three source-only exercises are usable and two
need revision. This supports rejecting that draft; it does not verify the five
annotation stages, which the live budget prevented. Automated real-SDK tests cover
those stages, exact source binding, aggregate accounting and failure preservation.

Reading placements remain ranges: German A1–A2 and the new French/Italian B1–B2;
Astra treated the assigned A1/B1 labels as defensible or lower-edge placements.
Do not force precise CEFR upgrades from this short sample. Reasonable compositional
hint boundaries and licensed tense interpretations remain review judgments; a
normalized straight/curly apostrophe alone is not a defect under current coverage
rules. No reviewer-proposed phrase replacement was patched into production.

## Next acceptance gate

After the shared daily allowance resets, run the final staged pipeline on new and
frozen German/French/Italian inputs and review its final annotated outputs in fresh
context. Calibrate the reviewer against independently labeled contrastive cases
(semantic roles, polarity/restriction, reference, quantities/temporal relations,
contextual lexical units and both chunk-boundary directions), including valid
alternatives and false-positive measurement. Test reviewer/model diversity rather
than treating same-model agreement as correctness. CEFR needs independent reading
assessment and richer texts; this change does not provide that calibration.
Native macOS accent entry, real-provider Logs UI acceptance and protected staging
remain separate open gates. Changes are uncommitted/unpublished.

## Artifacts

- [Synthetic partial persistence and responses](evaluations/systematic-quality-2026-10-22.new-inputs.json)
- [Free preflight](evaluations/systematic-quality-2026-10-22.free-preflight.json),
  [combined-output cross-check](evaluations/systematic-quality-2026-10-22.dots-combined.json),
  [final staged probe](evaluations/systematic-quality-2026-10-22.staged-practice.json)
- [Session accounting](evaluations/systematic-quality-2026-10-22.accounting.json) and
  [experiment provenance](evaluations/systematic-quality-2026-10-22.provenance.json)
- [Independent review](evaluations/astra-quality-systematic-2026-10-22.json),
  [exact packet](evaluations/astra-quality-systematic-2026-10-22.packet.json),
  [schema](evaluations/astra-quality-systematic-2026-10-22.schema.json),
  [CLI provenance](evaluations/astra-quality-systematic-2026-10-22.provenance.json)
