# Simpler local prototype — 31 October 2026

The user chose a usable prototype with editable translations/hints instead of automatic linguistic approval. A checkpoint of all prior implementation and experiments was committed first as `01c6a25`. This implementation changes the normal path; frozen research evidence remains historical.

## Behavior

- Default generation and structured model: `openrouter:nvidia/nemotron-3-ultra-550b-a55b:free`, reasoning disabled, typed tool output, zero-price catalog enforcement. Repository defaults, `.env.example` and the ignored local routing profile agree. Automatic fallback is empty; Groq is reserved for future small/fast-request routing. Existing caps, reservations, transport logs and usage remain intact.
- Original annotations use one generation request. The model returns translation plus occurrence-indexed hints, without group classifications or explanations. Local code checks nonempty text, exact source coverage, valid indices and ordering within groups; multiword/noncontiguous groups are supported. One bounded format repair remains. No source analysis, semantic critic or semantic revision runs in normal translation, metadata or exercise generation.
- Five exercises use one source-language drafting request plus one annotation request per draft: six model calls when no format repair is needed. Distinctness and source-copy checks remain local. Generation is not described as expert-reviewed or linguistically guaranteed.
- Original translation context now includes the practice body up to 4,000 characters, or bounded beginning/middle/end excerpts for longer texts. Previously it included only the preceding sentence. The normal prompt is `apps/backend/prompts/annotate_sentence.md`.
- `PROMPT_VERSION=v12-simple-context` and `structural-generation-v1` distinguish new cache entries from old semantic-review outputs. Saved texts/progress are not migrated or regenerated. Previously failed items can use the existing explicit retry action; completed original annotations stay saved.
- Hints remain optional through the existing Option / Option+Command shortcuts. Original-text typing remains available through provider/format/quota failures.
- “Edit translation & hints” saves sentence translation and existing hint text for originals or generated exercises. The server owns source words/grouping, scopes edits by owner, rejects stale saves with HTTP 409, and preserves progress. Active generation is protected; safe failed-job backoff permits corrections. Corrections stay out of the shared translation cache.
- Retry keeps already saved exercises. Explicit word/exercise regeneration can replace them, atomically, only after a new set is available. Failed regeneration preserves the previous set.

## Validation

Full `npm run check` passes: **270 backend / 38 frontend**, Ruff, Pyright, compilation and frontend typecheck/build. Full isolated Chromium suite: **54 passed**. Dedicated tests cover the real SDK's Ultra typed-tool serialization, single-pass call counts/usage, bounded repair, label-free groups, exact coverage, edit ownership/staleness, paragraph addressing, retry state, saved progress and browser failed-save recovery. Older semantic fixtures explicitly select the retained research flow and do not represent normal application calls.

A live synthetic check used “Die Katze sitzt im Garten. Am Abend geht sie nach Hause.” The initial two calls hit the old group-classification validator and were preserved as a failed attempt. After removing that leftover classification contract, the same bounded experiment owner completed one original annotation, five annotated exercises and metadata in **eight calls / 57.157 seconds**, without critics or semantic revisions. The combined two attempts used **10 HTTP 200 calls / 10,613 reported tokens / zero estimated app-ledger cost**, no paid/Groq fallback or new unknown reservations. Both attempts shared a 16-call / 80,000-token ceiling and the existing provider-global ledger; no quotas were reset. This is a connectivity/workflow check on synthetic German, not a quality benchmark or a latency guarantee.

The real browser flow imports a source, starts typing, saves a translation, reloads, completes the original sentence and verifies persisted completion. Another browser case edits a noncontiguous hint and retains its draft through a failed save. The disposable PostgreSQL acceptance database was unavailable, so live PostgreSQL was not rerun. Existing SQLite ResourceWarnings remain.

Evidence is in `docs/evaluations/simple-prototype-2026-10-31/`. No personal saved texts, jobs or progress were regenerated. No dependency, credential or provider limit changed. The ignored local model-routing configuration changed as requested. The development server was not restarted against the personal database.

## Next

Use the prototype on real practice sessions and fix concrete interruptions or incorrect hints as encountered. AI critic redesign, NMT alignment/provider selection, independent linguistic scoring and literary wording adjudication are parked research, not prototype launch gates. The user's disputed `matt` wording remains unresolved; this change does not force a gloss. Add targeted Groq routing later when a specific fast task warrants it. Hosted/private-beta security, recovery, native input and CEFR work remain separate backlog items.

## User acceptance

On 31 October 2026, Mikhail added a text in the running app and reported: “Translations and hints worked great, we can leave that for now.” This is the requested positive checkpoint. Follow-up changes are limited to broad poetry categorization and native macOS accent selection.
