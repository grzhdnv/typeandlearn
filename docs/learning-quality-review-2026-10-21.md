# Learning quality review — 21 October 2026

## Scope and method

A fresh Codex CLI session used **GPT-6 Astra at medium reasoning effort** to review
six original sentences and fifteen generated exercises across German, French and
Italian. It assessed full translation accuracy, contextual hint meanings/chunking,
reading CEFR labels, and exercise naturalness/teaching value.

Inputs were the frozen synthetic acceptance outputs from 20 October, not personal
learning texts. They predate `v4-minimal-hints`; this establishes a historical
quality baseline, not acceptance of the latest prompt changes. The reviewer saw
source sentences, translations, hints, assigned CEFR labels and target vocabulary.
It did not receive provider identities, prior review conclusions or this chat.
It was asked to assess reading difficulty before comparing the assigned level,
but the labels were visible, so this is not a blinded CEFR-labeling study.

The run used an ephemeral session, ignored user config/project documents, disabled
web search and selected a read-only sandbox. Captured events show no agent tool
calls. It returned successfully in 130.46 seconds; all 21 expected IDs occur once,
and the frozen input file's SHA-256 remained unchanged. Runtime capture remains
local-only; the reviewed source and report contain synthetic material.

- [Unmodified Astra review](evaluations/astra-quality-review-2026-10-21.json)
- [Provenance and independent structural validation](evaluations/astra-quality-review-2026-10-21.provenance.json)
- [Frozen source outputs](evaluations/minimax-acceptance-2026-10-20-final.json)

This is an independent **AI peer review**, not human expert adjudication or a
labeled gold benchmark. Semantic proposals need case-by-case review.

## Findings

Astra flagged 15 of 21 items for revision and passed six. It recorded 25 findings:
eight major, sixteen minor and one uncertain. Some findings overlap within an
item; these are reviewer flags, not independently verified failure rates.

| Language | Stored passage label | Astra reading range | Assessment |
| --- | --- | --- | --- |
| German | A1 | A1–A2 | Familiar vocabulary; subordinate clauses increase processing demands. |
| French | A2 | B1–B2 | The short passage mixes an accessible market sentence with a past counterfactual. |
| Italian | A1 | A2–B1 | Idioms, attached pronouns, imperatives and temporal constructions add difficulty. |

All passage ranges have medium confidence. These very short samples do not
establish calibrated CEFR thresholds; reading difficulty and learner production
proficiency must stay distinct.

### Strongest actionable evidence

The coordinator checked representative findings against the frozen packet:

- French `chez elle` was split into `chez → home` and `elle → she`, losing the
  construction and the stressed pronoun's contextual meaning. Compound tense
  hints also assigned `suis → went` independently of `rentré`.
- French `ne … pas` was represented as two separate `not` hints. A meaningful
  construction should survive even when its words are noncontiguous.
- Italian `prima di`, `prima che` and `in arrivo` were split into glosses such as
  `before / to`, `before / that` and `in / arrival`. Word coverage alone misses
  these semantic defects.
- Ordinary German groups such as `Am Bahnhof` and `der Zug` can be split while
  retaining legitimate separable verbs such as `fährt … ab`.
- The full translations were generally stronger than the hints. Astra flagged
  French `J’ai su acheter` as more naturally an achieved success (`managed to buy`)
  than `knew how to buy`; this interpretation is context-sensitive.
- Exercise situations sometimes appear vocabulary-driven: a ticket that lets a
  person see a train, or being at a market in order to have time. Repeated bread
  purchases/departure times limit variety. Some generated exercises raise the
  grammar level, while the French set avoids the source's harder counterfactual.
- Vocabulary targeting can lose lexical-unit meaning: practicing `stehen` does
  not necessarily reinforce `aufstehen`; literal uses of `ora` and `vedere` do
  not necessarily practice `non vedere l’ora`.

### Proposals requiring judgment

Do not adopt every suggested split mechanically. In particular, splitting French
`plus tôt → earlier` into `plus → more` and `tôt → early` is debatable under the
user's **minimal meaningful chunk** policy: a transparent grammatical construction
may still be a useful unit. Likewise, whether Italian `di` belongs in the preceding
idiom or following infinitival hint is a pedagogical boundary choice. These cases
must not become rigid singleton rules merely because an AI reviewer suggested them.

Astra also identified an ambiguous subject in Italian `arrivi`; a plausible English
pronoun should not be treated as the uniquely determined interpretation.

## Prioritized follow-up

1. Add semantic regressions for the confirmed construction/auxiliary/negation cases,
   covering both excessive grouping and misleading splitting. Keep longer necessary
   chunks and noncontiguous groups supported.
2. Improve the generation brief for plausible, varied scenarios and preservation of
   vocabulary units in their original senses. Distinguish reinforcement from a
   deliberate grammar/difficulty extension.
3. Calibrate CEFR against independent reference-reading examples and preserve
   uncertainty for mixed-difficulty or very short passages.
4. Run the same frozen synthetic cases through the current prompt and compare
   outputs to this baseline before declaring improvement. That fresh provider run
   has not been performed or scheduled by this review.
5. Build a held-out reference set using external labeled corpora; keep AI suggestions
   separate from authoritative labels and human/native-speaker adjudication.

No app code, prompts, provider configuration or learning records were changed by
this review. No personal text was submitted to the reviewer. Existing tests were
not rerun for this documentation-only addition; their preceding results remain
145 backend / 35 frontend / 46 Chromium tests.
