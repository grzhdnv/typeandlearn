# Paragraph-aware original-text annotations

Batching is experimental and disabled by default. Normal processing uses one sentence per request.

Original sentences are grouped by their stored paragraph boundary. Normal paragraphs
stay separate; very short adjacent paragraphs can share a request if both are below
20 source words and the combined request fits. Large paragraphs split at existing
sentence boundaries, preserving source order. There is no fixed five-sentence cap.
Generated exercises retain their prior generation/annotation workflow.

## Size and context

The planner estimates input tokens from UTF-8 payload bytes, includes HTTP JSON-string
escaping in its byte budget, and reserves overhead for system instructions, tools and
the request envelope. TRANSLATION_BATCH_INPUT_TOKENS defaults to 6000. Existing
LLM_MAX_REQUEST_BYTES and LLM_ANNOTATION_MAX_OUTPUT_TOKENS remain hard guards.
Output budgeting reuses 64 tokens per source occurrence, with fixed and per-sentence
ID overhead. These are conservative estimates, not a provider tokenizer.

Each batch includes a bounded document sample, the relevant paragraph context, and
stable sentence IDs with independent zero-based source-token maps. Context-only
sentences remain available even if their annotations are already saved/cached.
Very long paragraph context uses beginning/middle/end excerpts; target sentences
are always supplied in full. An indivisible oversized sentence uses existing
singleton/request guards and may require the user to choose a shorter source.

## Validation, persistence and retry

The model returns a typed list of sentence IDs, translations and indexed hints.
The existing binder independently verifies exact occurrence coverage and restores
source spellings for each sentence. IDs are strict integers. Output order is
irrelevant: local mapping preserves original sentence identity/order. Missing,
duplicate, blank and invalid-index entries remain unfinished; unknown IDs are ignored.
A model structurally copying an equally sized wrong English meaning still requires
human review, just as with the preceding single-pass prototype.

Valid siblings are saved and cached before only the unfinished sentences receive
one singleton attempt. The singleton path retains existing bounded format repair.
An entirely malformed response retains the existing one bounded whole-response
format repair because its items cannot be reliably parsed. A batch transport failure
leaves its items pending for ordinary retry enrichment; it does not fan an outage
into one immediate call per sentence. Completed sentences and valid cache hits are
excluded before planning. Retry reuses saved results and preserves progress.

Cache identity includes document and paragraph context plus the namespace suffix
:paragraph-batch-v1. It remains stable when retry batch membership changes. Older
saved annotations and caches are not edited. Usage is accounted once per actual
provider request at transport, with aggregate fallback accounting for compatible
adapters that do not record it themselves. Batch calls appear as translation_batch
in Logs, linked to the source. All owner/lease checks, rate limits, paid/free policy,
usage caps and local-minute waiting behavior remain in force.
