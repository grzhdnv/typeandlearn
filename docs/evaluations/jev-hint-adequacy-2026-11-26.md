# Jev hint adequacy pilot

TypeAndLearn now asks Jev 1.14.0 a direct yes/no question for each proposed learning unit. The question includes the sentence, saved English translation, selected source occurrences, gloss, actual English links, and optional note. A separate multiple-choice question supplies feedback for the generator. The initial pilot used a 0.70 adequacy threshold. Seven of the ten article sentences triggered a targeted revision.

## Calibration

The eight examples were labeled before testing. The four adequate examples scored 0.76–0.88. Three of the four inadequate examples scored below 0.70: “runs” for *schläft* (0.02), “was held” for *wurde abgestimmt* (0.61), and “on” for a stray *an* before a name (0.21). Jev accepted the overgrouped *in Berlin* at 0.84. The cutoff is provisional and the calibration cases are too few to infer a general error rate.

An initial experiment used confidence in the selected diagnostic category to route hints. That differs from the probability the hint is adequate. For example, Jev labeled “was held” adequate with 0.44 choice confidence. The production implementation uses the separate adequacy probability for the accept/revise decision.

## Article pilot

Ten source sentences were selected before generation. The free OpenRouter generator produced the candidates. The first run delivered structurally valid candidates for six sentences. Fixing highlight normalization recovered three more from the same saved responses. The remaining sentence (case 8) used one fresh generation run through the complete final pipeline. All revisions went through the generator's existing governed transport. The pilot never published hints or changed learner progress.

| Case | Initial groups | Sent back | Withheld after revision |
| --- | ---: | ---: | ---: |
| 1 | 5 | 1 | 0 |
| 2 | 5 | 2 | 2 |
| 3 | 6 | 0 | 0 |
| 4 | 3 | 0 | 0 |
| 5 | 6 | 1 | 1 |
| 6 | 6 | 4 | 3 |
| 7 | 4 | 1 | 0 |
| 8 | 6 | 2 | 2 |
| 9 | 1 | 0 | 0 |
| 10 | 4 | 2 | 0 |
| **Total** | **46** | **13** | **8** |

Of 13 flagged groups, five passed after revision. Passing on a second judgment does not imply that the revision improved the hint. At least five original hints already had defensible meanings and notes: *Zelenski*, *übersetze*, *eine*, *euch*, and *kann*. Two of those, *übersetze* and *eine*, ended up unavailable. Three other initial concerns had concrete learner impact:

- *sein* in *Wie kann das sein?* lost its incorrect “modal perfect” explanation while keeping the gloss “be.”
- *mal* in *Ich übersetze das mal …* was glossed “once.” The system withheld it after the revision failed validation. The accepted hints for the rest of the sentence survived.
- *Showotes* lost its unsupported proper-name grammar note, but its English gloss still copied the suspect caption. Jev accepted the revised group. In the podcast sentence, Jev also accepted “in the canal” for *im Kanal* at 0.85, consistent with a misleading saved translation.

The median initial Jev pass took 0.24 seconds per sentence in this run. For the nine replayable drafts, review plus any regeneration took a median 5.35 seconds; case 8 took 17.36 seconds including fresh generation. These are single-run wall times.

## Rollout

Review remains opt-in. The pilot supports using it to find questionable hints; its decisions still discard useful hints and miss contextual mistakes. The integration preserves explicitly unavailable source groups, limits regeneration to one semantic revision, and supports the app's existing retry path for service failures. More varied, independently scored passages are needed before enabling automatic withholding across the library.
