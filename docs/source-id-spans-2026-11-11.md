# One source-ID scheme for English spans — 11 November 2026

## Protocol and compilation

Every hint supplies word_indices from the sentence's zero-based source_tokens map.
Its english_spans contain plain text plus source_indices from that SAME map, limited
to the hint's own word_indices. A shared idiom span can reference multiple source IDs;
a multiword English phrase can reference one source ID. Alternatives may reference
an ID again. Empty source_indices are reserved for punctuation/separators.

Local validation enforces complete/unique sentence occurrence coverage, ordered hint
IDs, strict/range-bounded source IDs, within-hint span membership, unique/ordered span
IDs and collective coverage of every word in each hint. Empty English text and marker
brackets are rejected. Hint groups are sorted into source order before storage to
preserve repeated-word occurrence behavior even if model groups arrive out of order.

The compiler maps source IDs into the existing one-based display positions inside
that hint group. For source IDs 1 and 4 describing a separable verb, the model can
return source_indices=[1,4], text="brings along"; the app stores [1,2:brings along].
A one-word source with English "would like" produces [1:would like]. The model never
writes display markers or counts English-word/group-local positions. Literal punctuation
is joined with readable spacing. The stored/API/frontend words+hint shape is unchanged.
No schema migration or saved-annotation rewrite is required.

Normal originals and generated-exercise annotations use this wire format. Experimental
batching stays parked on its previous protocol. Existing single-ID source binding,
focused context, concurrency three, quota queueing, free-only policy, bounded format
repair, owner/job guards and all spending/token/request caps remain. Prompt version
is v15-source-spans (default configuration), isolating future cache
entries. Existing saved translations, manual edits, source and progress stay intact.

## Verification

Full checks: **371 backend / 49 frontend**, Ruff/Pyright/compile/build; full isolated
Chromium: **67 passed**. Tests cover shared/noncontiguous spans, one-to-many English,
reordered repeated words, alternatives, punctuation, missing/cross-group/out-of-range/
duplicate links, strict ID types, marker injection rejection and actual SDK bounded
repair/accounting. Existing reader/editor/highlight/progress behavior remains compatible.
