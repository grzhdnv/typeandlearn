# Fresh current-prompt quality comparison — 21 October 2026

## Result

The current `v4-minimal-hints` sample shows some better construction handling,
but still has clear semantic errors. **Do not treat this run as learning-quality
acceptance.** A fresh German exercise translated `halb neun` as “half past nine”
in both its full translation and its hint; the correct time is half past eight.
French still has misleading `chez elle` hints and an optimistic A2 passage label.
Italian construction handling improved, while exercise situations remain weak.

## Reproduction and scope

The unchanged German/French/Italian synthetic sources from the baseline were run
through real preprocessing, metadata, filtering, translation, exercise generation,
validation, temporary SQLite persistence and fresh readback. The same free MiniMax
model was used to reduce provider confounding; provider identity was withheld from
the reviewer. The live catalog/key preflight verified free routing and allowance.
All provider keys/routing/caps in the app profile were preserved; paid fallback
was not configured for this run. No personal learning text was used or altered.

French and Italian completed first time with five attempts each. German's first
run had three successful calls and one connection failure. It was preserved and
retried once; the accepted German run used six attempts, including a translation
coverage repair (one missing occurrence and two extra occurrences). The failed
coverage output was rejected, and the repaired output validated.

Across both runs: **20 attempts, 19 HTTP 200 responses, 34,570 returned tokens and
$0 reported provider cost**. The unknown call retained its conservative 4,371-token
reservation; this is not returned usage. The three accepted samples account for
16 attempts and 31,083 returned tokens. Existing caps/accounting were not reset.
All 21 saved items passed the current structural/coverage/chunk-metadata checks.
Temporary learning stores were cleaned up by the runner.

A separate fresh Codex CLI session used **GPT-6 Astra, medium effort**, with the
same four-dimension rubric and no previous review conclusions. All 21 expected
IDs were reviewed exactly once; captured events show no agent tool calls. Review
completed in 94.49 seconds. The reviewer saw the assigned labels, so CEFR assessment
was not blinded to them. The sample and source hashes remained unchanged.

## Comparison

| Aspect | Historical baseline | Fresh current sample | Interpretation |
| --- | --- | --- | --- |
| Original inputs | Same six source sentences | Same six source sentences | These original items are directly comparable. |
| Original hint examples | German ordinary phrases grouped; Italian `prima di` split | German original hints passed review; `prima di` correctly grouped | Useful local improvement. |
| French contextual hints | `chez → home`, final `elle → she` | `chez → home`, final `elle → herself` | Still misleading; changing the pronoun gloss did not solve the construction. |
| German reading label | A1 | A2 | Compatible with both reviews' A1–A2 range; not calibrated proof. |
| French reading label | A2 | A2 | Both reviews suggest B1–B2 for the complete mixed-difficulty passage. |
| Italian reading label | A1 | A2 | More compatible with both reviews' A2–B1 range. |
| Generated exercises | Several forced/weak scenarios | Several forced/weak scenarios, plus a new clock-time error | Generation remains semantically unreliable. |
| AI item verdicts | 6 pass / 15 revise | 9 pass / 12 revise | Descriptive flags only; not a measured quality improvement rate. |

The generated exercises are different sentences, so `DE-G3` in one run is not a
matched test item against `DE-G3` in the other. A single stochastic generation and
AI review cannot establish significance or stable CEFR improvements. The metadata
prompt was unchanged; label movements may reflect ordinary model variation.

### Evidence checked against the fresh packet

- **DE-G3:** `Der Zug steht um halb neun Uhr am Bahnhof.` was translated with
  “half past nine.” The source convention is 8:30, as also stated in
  [Goethe-Institut teaching material](https://www.goethe.de/resources/files/pdf250/didaktische-materialien-zu-gfdz-v4.pdf)
  (Arbeitsblatt 7; indexed text explicitly maps 8:30 to `halb neun`).
- The clock hint's `kind: construction` and plausible-sounding reason did not
  prevent the wrong meaning or the inclusion of unnecessary surrounding words.
  A reason string is not independent semantic evidence.
- **FR-O2:** the full translation remains acceptable, but the isolated hints
  `rentre → goes`, `chez → home`, `elle → herself` lose the return/home relation
  and the stressed pronoun's contextual meaning.
- **FR-O1 / IT-O1:** the hints omit subjects encoded in `j’avais` and the Italian
  anticipation expression, even though the full translations include them.
- **IT-O2:** `prima di → before`, `comprare → buying` now preserves the temporal
  construction without absorbing unnecessary surrounding words.
- Italian station exercises still have underexplained motivations/sequencing;
  one closely repeats the original anticipation idiom. French exercises remain
  substantially easier than the past-counterfactual source sentence.

Do not mechanically adopt all suggested splits. The review again recommends
splitting `plus tôt`; whether that is helpful is a pedagogical boundary choice.
The user's rule remains **minimal meaningful chunks, with no fixed word-count cap**.

## Next concrete work

1. Add independently grounded semantic fixtures for German clock times, French
   `chez + stressed pronoun`, compound/encoded subjects, and Italian temporal
   constructions. Check meaning and chunk boundaries, not just coverage.
2. Improve prompts for contextual glosses and plausible, varied exercises; preserve
   lexical units and explicitly distinguish preparatory from extension exercises.
3. Calibrate reading difficulty with independent reference texts, especially French
   counterfactual/mixed-difficulty passages; do not promote these AI ranges to gold.
4. Rerun frozen semantic cases after changes and reserve separate held-out examples.

No app code, prompt, learning-record or configuration changes were applied as part
of this comparison. Prior lint/types/build and 145 backend / 35 frontend / 46 browser
results remain unchanged; no blanket test rerun was needed for these report additions.

## Artifacts

- [Fresh complete sample, provider responses and attempt accounting](evaluations/current-prompt-quality-2026-10-21.json)
- [Preserved initial German failure](evaluations/current-prompt-quality-2026-10-21.failed-german.json)
- [Initial free-model preflight](evaluations/current-prompt-quality-2026-10-21.preflight.json)
- [German retry preflight](evaluations/current-prompt-quality-2026-10-21.retry-preflight.json)
- [Unmodified fresh Astra review](evaluations/astra-quality-current-2026-10-21.json)
- [Generation/review provenance and structural validation](evaluations/current-prompt-quality-2026-10-21.provenance.json)
- [Historical quality baseline](learning-quality-review-2026-10-21.md)
