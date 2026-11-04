# TypeAndLearn Typing Engine Behavior Specification

This specification defines the authoritative behavior, state transitions, input event handling, and metric calculations for the TypeAndLearn typing engine.

---

## 1. Core Principles and Invariants

1. **Deterministic Reducer**: The core typing state machine is a pure function: `(TypingState, TypingEvent) -> TypingState`. It contains no side-effects, DOM queries, or timers.
2. **Immutable Event Log**: Every user keystroke, deletion, pause, and composition action is captured as a timestamped event. All session metrics (WPM, accuracy, consistency, error points) can be deterministically replayed and verified.
3. **Unicode Grapheme Integrity**: Target texts and user inputs are normalized using Unicode Normalization Form C (NFC). Comparison occurs at the grapheme cluster level via `Intl.Segmenter(..., { granularity: "grapheme" })`, ensuring accented letters (`é`, `ñ`, `ü`) and multi-byte characters are never split into invalid codepoints.
4. **Clean-Room Autonomy**: This specification describes original behavior. No implementation details or algorithms may be copied from GPL-licensed software.

---

## 2. Input Event Model

The engine operates on a discrete sequence of events:

```typescript
export type TypingAction =
  | { type: "KEY_DOWN"; char: string; timestampMs: number }
  | { type: "BACKSPACE"; mode: "char" | "word"; timestampMs: number }
  | { type: "COMPOSITION_START"; timestampMs: number }
  | { type: "COMPOSITION_UPDATE"; data: string; timestampMs: number }
  | { type: "COMPOSITION_END"; data: string; timestampMs: number }
  | { type: "PASTE"; text: string; timestampMs: number }
  | { type: "RESTART"; timestampMs: number }
  | { type: "PAUSE"; timestampMs: number }
  | { type: "RESUME"; timestampMs: number };
```

---

## 3. Session Lifecycle State Machine

```
[IDLE] ---> (First Keystroke) ---> [ACTIVE] ---> (Target Complete) ---> [COMPLETED]
  ^                                  |   |
  |--- (RESTART Action) -------------+   +---> (Idle > 5s) ---> [PAUSED] ---> (Keystroke) ---> [ACTIVE]
```

1. **IDLE**: The target sentence is loaded and rendered. The caret rests on the first grapheme. The timer is stationary (`elapsedMs = 0`).
2. **ACTIVE**: Triggered on the first non-modifier keystroke. Timers run, and input events are recorded.
3. **PAUSED**: If no input event is received for 5.0 continuous seconds, the active session enters `PAUSED`. Time spent paused is excluded from active typing duration.
4. **COMPLETED**: Reached when all target characters have been addressed according to the completion policy. Timers stop and immutable session results are sealed.

---

## 4. Keystroke Evaluation & Error Classification

For each target grapheme $G_i$ and typed grapheme $T_i$:

- **Correct**: $T_i = G_i$. The glyph is rendered with the `.text-completed` aesthetic.
- **Incorrect (Mistake)**: $T_i \ne G_i$. The glyph is rendered with `.text-error` and flagged in the mistake log.
- **Extra Characters**: If the user continues typing within a word beyond the target word length before pressing space, extra characters are styled as overflow errors.
- **Missing Characters**: If the user skips a word boundary (by pressing space prematurely), the untyped target characters are recorded as missed.

### Deletion Rules
- **Single Backspace**: Pops the most recently typed grapheme and moves the caret backward by one grapheme position.
- **Word Backspace (`Ctrl+Backspace` / `Option+Backspace`)**: Removes all typed graphemes back to the beginning of the current word or preceding space.
- **Locked Words (Optional Policy)**: Completed words cannot be backspaced into once the subsequent word has begun, preventing artificial stat inflation (configurable per mode).

---

## 5. Metric Semantics & Calculations

All calculations derive directly from the event stream:

### 1. Active Duration ($T_{\text{active}}$)
$$T_{\text{active}} = \sum (\text{Active Intervals}) - \sum (\text{Pauses} > 5.0\text{s})$$
Expressed in minutes: $M = \frac{T_{\text{active}}}{60{,}000\text{ ms}}$.

### 2. Standard Net Words Per Minute (WPM)
A standardized word is defined as exactly 5 characters:
$$\text{Net WPM} = \frac{\text{Correct Characters} / 5}{M}$$
*If $M = 0$, Net WPM = 0.*

### 3. Raw Words Per Minute (Raw WPM)
Includes all registered keystrokes regardless of accuracy:
$$\text{Raw WPM} = \frac{\text{Total Input Keystrokes} / 5}{M}$$

### 4. Accuracy Percentage
$$\text{Accuracy} = \frac{\text{Correct Keystrokes}}{\text{Total Registered Keystrokes}} \times 100\%$$

### 5. Consistency Percentage
Computed as the coefficient of variation ($100\% - \sigma / \mu$) of rolling 1-second keystroke speeds across the active session.

---

## 6. Caret Dynamics & Focus Recovery

1. **Caret Positioning**: The visual caret coordinates are tied to the bounding rect of the active target grapheme. On newline wrap, the caret animates smoothly to the start of the next line.
2. **Focus Stealing Guard**: Clicking anywhere within the typing card focuses the hidden `<textarea>` element.
3. **Blur Suppression**: If the browser window loses focus, the engine immediately transitions to `PAUSED` and displays a subtle "Click or press any key to focus" overlay.

---

## 7. Keyboard Shortcuts

| Shortcut | Scope | Action |
| --- | --- | --- |
| `Ctrl+R` / `Cmd+R` | Inside Typing Canvas | Restarts current typing drill (prevents browser reload) |
| `Esc` | Anywhere | Restarts current typing drill |
| `Alt` / `Option` (Hold) | Inside Typing Canvas | Highlights current word and reveals contextual hint |
| `Alt+Cmd` / `Option+Meta` (Hold) | Inside Typing Canvas | Reveals full sentence translation |
| `Enter` | Completed sentence review | Loads the next sentence; finishes practice after the final results have been reviewed |
| `[` and `]` | Typing Canvas or Practice Header | Navigates to previous / next sentence; when the bracket matches the next target character, types it literally |

### Sentence transitions

Completing an original or generated sentence saves its result and keeps the
completed text, mistakes, and hints visible for review. A “Sentence complete —
Enter to continue” prompt appears. There is no timer; Enter loads the next sentence
with a fresh attempt and typing focus. Results appear after the final sentence. Navigation shortcuts reset the newly selected attempt without
marking skipped sentences complete. Held bracket keys do not repeat navigation;
shortcuts do not intercept other editable fields or IME composition.

New practice visits and page reloads resume at the first unfinished original
sentence. If every original sentence is complete (100% progress), they start at
sentence one for another pass. Saved completion progress is retained. Background
enrichment refetches preserve the current sentence and typed attempt during the same visit.

## 8. Special-character instructions

Below the translation-key explanation, a native collapsed disclosure labeled
“How to type special characters” lists the non-ASCII letters found across the
selected original text or generated drills. It stays stable between sentences,
changes with the selected practice tab, and is omitted when no such letters exist.
The guide deduplicates canonically equivalent Unicode spellings, groups letters
that share an accent shortcut, preserves uppercase instructions, and explains
switching keyboard layouts for unmapped letters. Shortcuts are explicitly labeled
**Mac · U.S./ABC keyboard**; the app does not infer a user's keyboard layout from
the text's language or operating system. Other layouts and Windows/Linux receive
system-keyboard guidance instead of assumed Mac shortcuts.

The disclosure and its help link participate in normal keyboard navigation.
Space/Enter on its summary toggle the guide without focusing the typing input or
changing practice progress/metrics. The guide is instructional; it does not change
native input handling or fix the separately reported macOS hold-to-select issue.

Shortcut references: [CMU language keyboard reference](https://www.cmu.edu/dietrich/lcal/mlrc/student-resources/keyboard-shortcuts.html),
[UT Austin French accent reference](https://laits.utexas.edu/jnl/accents.html),
[Apple Keyboard Viewer](https://support.apple.com/guide/mac-help/use-the-keyboard-viewer-mchlp1015/mac).

## 9. Enrichment failure explanations

Library cards show persisted enrichment failures as readable text, not only a
hover tooltip. The practice page presents the same reason in an accessible alert.
Application daily-token failures explain that the next request cannot fit the
remaining allowance, even when actual usage is below the cap: existing usage,
pending reservations and the conservative next-request reservation all count.
Messages include known UTC reset times. Paid daily/monthly limits, temporary
provider rate limits/outages, credentials and exhausted output validation are
distinguished. A provider's billing error is not mislabeled as an application cap.

Only known policy codes, bounded numeric fields and fixed safe text contribute
to these messages. Provider error bodies, prompts, malformed model responses and
credentials are never echoed into library metadata. Metadata language-detection,
strict vocabulary filtering, translation and drill-generation failures retain
safe reasons at their existing failure boundaries. Optional metadata/filtering
fallback behavior is unchanged. Existing generic failures are not guessed or
rewritten; retry is required to capture a newly classified failure.


## 10. Vocabulary frequency counts

Each top-frequency chip shows a small current-text occurrence count in its upper
right corner and the account’s total for that language in its lower right corner.
A legend and individual count labels distinguish the two. These counts stay tied
to the saved source vocabulary when switching to generated practice sentences.

The language total includes the current text and all saved vocabulary rows in the
account’s texts of that language, even words outside another text’s displayed top
15. Deleting a text removes its contribution on the next fetch; repeated practice
does not add occurrences. Other owners and languages never contribute.

Counts reflect the existing filter’s saved word forms (spaCy may use lemmas; AI
filtering may retain surface forms), rather than a fresh raw-source recount.
Canonical Unicode spellings are combined, while lexical case and German ß/ss
distinctions are preserved. No provider calls, backfill or schema migration are
needed. The API exposes `count` and `language_count` on each top word.


## 11. LLM request logs and daily allowance

The Logs navigation opens `/logs`. History is newest-first, paginated and filtered
by text ID or status. Each provider transport attempt captures its source text
ID/title, task, provider, requested/returned models, time/duration, HTTP status,
full request body (including system messages/schema) and raw response body. Input,
output, total and cached tokens plus estimated cost are shown when known. Unknown
usage is never shown as zero. Each bounded repair or fallback is a separate entry;
a shared run ID associates attempts within one logical AI task. HTTP success does
not establish that the application's output validation accepted the result.

Capture starts with this feature. Historical prompts/responses are not fabricated
from existing usage records; cache hits make no provider call or log. Local policy
blocks and network errors are visible. In-progress entries survive a process crash;
no response is invented afterward. Duration includes local quota waiting/preflight.

The daily bar uses existing owner-scoped usage accounting, including calls made
before content logging existed. Pending and unknown reservations reduce available
allowance. It displays used/reserved/remaining/limit and next midnight UTC, with
the reset also rendered in local time. Usage refreshes every 15 seconds while
visible; Refresh updates history without initiating AI work. Paid-provider limits
continue to apply separately.

Log list/detail/usage APIs use the existing owner identity dependency and no-store
responses. List responses exclude prompt/response bodies; expanding one request
loads its private content. Rendering is escaped text. Authorization headers are
not stored, and request content never enters quota records or application logs.
Deleting a text removes its logs; account export includes owned logs and account
erasure removes them while preserving anonymized quota/spend reservations.
SQLite serialization and PostgreSQL row locks/cascades protect audit updates
against deletion; late responses cannot recreate deleted records. Logs otherwise
remain in the local database. The additive migration retains history on a
compatibility rollback to the previous app, and re-upgrade adopts it.

## 12. Composition key ownership and final input

While a composition is active, Backspace, Enter, brackets and restart shortcuts
belong to the IME. The input and global handlers also honor `isComposing` and
legacy key code 229. Interim text does not become typing keystrokes; only the
`compositionend` payload commits through the reducer, normalized to NFC. Empty
composition cancellation leaves committed progress intact.

A final composition-specific input or same-turn input echo must not commit twice.
An ordinary following key resumes normal input, including another identical letter.
The native textarea retains committed text instead of clearing each input. Native
replacement is diffed in NFC graphemes, so selecting an accent refines its base
letter once, including accuracy accounting. Earlier genuine mistakes remain.
A final base letter that can become the target accent does not seal results;
native replacement completes it, or Enter finishes an intentionally unaccented answer.
Eight browser regressions cover composition, replacement after a prefix and final
accent completion. The user confirmed both macOS Option+U and hold-letter/number accent input work.
Automation could not invoke the picker even in a plain control field; physical
acceptance is based on that user confirmation. See
`ime-input-acceptance-2026-10-21.md` for the earlier baseline.

## 13. Minimal meaningful hint chunks

Word hints default to one source word and its contextual English meaning. Several
English words may explain a single source word. Combine source words only when
an idiom, separable verb or grammatical construction would become misleading if
split, and include no surrounding material that can stand on its own. There is
no fixed two-word limit: `in spite of` may be one minimal chunk; an ordinary
phrase such as `im großen Garten` remains three word hints.

New multiword groups carry `kind` (`separable_verb`, `idiom`, `construction`) and
`reason` identifying the construction and explaining why a smaller split misleads.
Single words default to `kind: word`, `reason: null`. Exact source-occurrence
coverage, a permitted kind and nonempty justification are validated before new
LLM output is accepted or cached output reused. Invalid output enters the existing
bounded repair/fallback flow. Validation does not independently prove the model's
linguistic justification; labeled learning-quality review remains necessary.
Legacy saved groups remain readable. Prompt/cache default: `v4-minimal-hints`.


## Reviewed learning content (22 October 2026)

New AI metadata, translations and exercises must pass a fresh semantic review after
structural validation. Review material defects, allow one full revision, then stop
with an actionable error if defects remain; uncertainty alone is nonblocking.
Preserve saved work on failure. Keep all calls within existing quotas and logs.
Exercise generation receives source meaning, reading-level guidance and lexical
units. Review source-only drafts for plausible varied practice; annotate each
approved exercise through the original-text translation/hint path. A failed
annotation cannot publish a partial set. Source/excerpt word sequences also reject
copied source sentences during bounded draft validation; a model's approval does
not bypass that rule.

Translation review first obtains candidate-blind source evidence in a separate
request: lemmas, grammatical roles, contextual contributions, linked constructions
and unresolved references. The critic then sees this evidence and the actual
candidate, checking every hint's English meaning/language and all multiword groups.
The analysis does not see generator rationales or candidate content, remains
fallible, and must not override the original source. Complete occurrence coverage
and valid relation indices are mandatory. Analysis calls use the same governor,
usage accounting and logical run as generation/review. Do not equate same-model
agreement with linguistic acceptance.
Reviewed cache reuse requires the current policy plus the same case-sensitive NFC
source, context and title. Existing saved content is not retroactively reviewed.
Current policy is `semantic-review-v6-indexed`, with prompt default `v11-indexed-hints`.
Generation uses wire-only source occurrence IDs rather than asking the model to
copy source strings or enumerate source-word objects. Local binding reconstructs
stored/public hint words and rejects duplicate, missing or invalid positions.
Source evidence and reviewer audits use required occurrence-keyed objects; local
decoding supplies audit indices and relation-to-hint links. Public hint/API shapes
remain unchanged. Cross-hint polarity, restriction, auxiliaries and participants
are audited against linked source relations. A correct full translation does not
rescue unsupported hints. Compatible pronouns and natural English ellipsis remain
acceptable. Technical grammatical commentary is excluded from learner hints.

Source evidence is reused across the one semantic revision, while each critic sees
a fresh candidate with original task input and no earlier verdict or rationale.
Format repairs retain original inputs and concise validation feedback but omit
replayed invalid answers/reasoning; full transport logs preserve the original
response. Required coverage proves completeness, not linguistic correctness.

Provider `json_validate_failed` repair shares the existing one-repair SDK budget;
unknown billing retains its conservative reservation. Ordinary bad requests do
not become repair attempts. See `learning-quality-followup-2026-10-22.md` for costs,
evidence and limitations; the earlier systematic report is historical.


## Leading metadata and practice-body boundaries (23 October 2026)

New uploads preserve the complete source and checkpoint a separate practice-body
start before publishing sentences. Clear labeled metadata, dated bylines and known
title/author pairs can be recognized locally. Ambiguous short opening blocks need
metadata confirmation; unconfirmed opening verse remains content. Confirmed headers
must match complete leading source lines and their title/byline roles, leaving a
nonempty body. Later narrative mentions and movement headings are retained.

Sentence preparation, vocabulary and exercise-source context use the body. The
boundary is frozen with preparation; retries and metadata edits do not resegment
saved sentences or shift completion. Existing imports do not receive this policy
retroactively. See `intake-headers-2026-10-23.md` for acceptance and limits.
