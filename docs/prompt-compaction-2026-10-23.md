# Prompt compaction and readable request logs — 23 October 2026

The user identified repetitive system instructions and unreadable escaped user
messages. Nine active prompt files shrink from 18,109 to 10,154 UTF-8 bytes
(43.9%). This measures instruction text, not total request tokens or latency;
provider output schemas, source evidence and generated output still consume tokens.
The unused legacy `text_to_db.md` is unchanged and excluded.

| Prompt file | Before bytes | After bytes | Reduction |
| --- | ---: | ---: | ---: |
| `review_metadata.md` | 1,003 | 650 | 35.2% |
| `review_translation.md` | 3,620 | 1,831 | 49.4% |
| `review_practice.md` | 2,025 | 1,278 | 36.9% |
| `filter_words_prompt.txt` | 714 | 355 | 50.3% |
| `translate_sentence.md` | 2,953 | 1,504 | 49.1% |
| `analyze_source.md` | 1,696 | 976 | 42.5% |
| `generate_practice.md` | 2,595 | 1,153 | 55.6% |
| `metadata_prompt.txt` | 2,427 | 1,677 | 30.9% |
| `review_learning.md` | 1,076 | 730 | 32.2% |

## Message contract

Every production task serializes one compact JSON data object. Translation uses
`language`, `title`, `context`, `sentence`, `source_tokens`; practice uses `language`,
`words`, `learning_context`; metadata uses `source`; vocabulary uses `language`,
`raw_frequencies`. Review embeds the original object in `task_input`, alongside
`candidate` and, for translation, independently generated source evidence.
There is no serialized label-based prompt inside `task_input`. Revisions add a
`revision` object with previous candidate/material issues only to the generator;
the fresh reviewer and source analysis receive original input without revisions.

Real line breaks are encoded as `\n` in HTTP JSON, then decoded into actual
line breaks by the API. The old Logs view serialized the entire request for
inspection, exposing escapes and full schemas as the default display. Logs now
renders decoded messages under their roles and decodes native/tool-call responses.
Raw request and response JSON remain expandable, with original stored data intact.
The viewer parses JSON boundaries rather than replacing literal backslash sequences;
Unicode, literal paths and HTML-looking text remain text.

## Preserved checks and runtime

Independent source analysis, all-hint semantic review, grouping audits, header
boundary rules, CEFR guidance, typed schemas, validators, one semantic revision,
bounded SDK repair, accounting and fallback remain. Compression does not establish
linguistic equivalence or solve the critic's known false accepts. Live linguistic
calibration and PostgreSQL integration were not run for this change.

Prompt cache version becomes `v10-compact-inputs` in Settings and `.env.example`;
previous saved practice/progress is preserved. Evaluation tooling uses the same
object input as production. No dependencies or new provider calls were introduced.
Chloë #39/job #10 finished successfully before backend code edits; it was not
regenerated. Development reload also activated the saved two-second Groq wait.

## Verification

210 backend / 38 frontend / 51 Chromium pass, along with Ruff, Pyright, Python
compilation and frontend types/build. Existing SQLite ResourceWarnings remain. Coverage
includes real-SDK request serialization/review blinding, delimiter-looking source
context preserved as data, decoded/literal newlines, tool output, inert HTML text,
raw JSON round trip, polling updates and full library/practice browser flows.
