# IME input follow-up — 21 October 2026

## Result

Two browser event-handling problems are fixed in the working tree:

- Backspace and practice/restart shortcuts now stay with an active IME, including
  events missing `isComposing` and legacy key code 229. Previously Backspace could
  delete already committed practice text while the user edited a composition.
- `compositionend` owns the committed text. Composition-specific final input events
  and a same-turn final input echo do not insert that text twice. The short-lived
  echo guard clears on a new ordinary keydown, the next timer turn, a new composition,
  or component cleanup. The reducer, scoring policy and paste restrictions are unchanged.

Both regression scenarios failed against the preceding implementation. Five new
browser tests cover shortcut ownership, final input ordering, cancellation, legacy
keys and a following identical real letter. One uses Chromium's actual
`Input.imeSetComposition` / `Input.insertText` path, including decomposed acute
accents normalized to NFC, rather than only dispatching synthetic DOM events.

## Acceptance

- Full `npm run check`: Ruff, Pyright, compilation, frontend types/build,
  **139 backend / 35 frontend tests** passed with isolated SQLite and blank keys.
- Full `npm run test:e2e -- --workers=2`: **46 Chromium tests passed**.
- Existing SQLite unclosed-connection ResourceWarnings remain a separate finding.
- No database/provider code changed; PostgreSQL acceptance was not rerun.

Read-only acceptance of the formerly failed item found status `processed`, stage
`completed`, no saved error, 12/12 translated source sentences, five translated
drills and 12 completed source sentences. No retry, regeneration or inference was
triggered. The Logs page had no captured requests; old bodies are unrecoverable.
Local frontend and backend health were HTTP 200 after restarting the dev launcher.

## Remaining native-input gate

This does **not** establish that the macOS hold-and-number accent picker works.
A held-key automation in the in-app browser emitted an ordinary key pair without
opening the OS picker. The separate native Safari inspection stalled and was
interrupted; no native event trace was obtained. The ordinary input path still
clears its DOM value after insertion, which may affect native replacement, but
that hypothesis is unverified and this change does not alter that path.

Reproduce the actual picker with a synthetic target containing `é`, `ü` and `à`;
check number selection and cancellation, Option dead keys, Backspace, sentence
completion and reported accuracy. Capture event types/ranges only for synthetic
input before deciding whether the DOM must retain editable context. Do not mark
this native-input task complete based on simulated events or Chromium IME alone.
CEFR/hints/exercise naturalness review and protected staging remain open.

Event semantics references: [W3C UI Events](https://www.w3.org/TR/uievents/)
and [Input Events Level 2](https://www.w3.org/TR/2026/WD-input-events-2-20261015/).
These describe composition events; they do not prove a particular OS picker flow.
