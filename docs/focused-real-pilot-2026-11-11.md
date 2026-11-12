# Focused request pilot — 11 November 2026

## Results

| Case | Target words / context chars | Calls | Elapsed | Outcome |
| --- | --- | --- | --- | --- |
| Reference | 10 / 116 | 1 | 4.53 s | Passed translation, source occurrence and marked-span checks |
| Opening | 23 / 183 | 2 | 11.63 s | Initial occurrence coverage failure; repair fixed coverage but retained incorrect English-span positions; rejected |
| Longest | 63 / 227 | 2 | 24.58 s | Coverage passed both attempts; incomplete/incorrect source-group positions in English markers survived repair; rejected |

All **five** physical responses were HTTP 200 with finish_reason=tool_calls. No
length-cap termination, corrupted multilingual prose or fake-tool text was observed
in this small pilot. Full-sentence English translations were coherent on inspection,
though the longer one retained some awkward source phrasing. This is an initial
coordinator inspection, not independent linguistic gold acceptance.

Only **1/3** cases passed all current validation. For the other two, the final
candidate's word_indices covered each target source occurrence exactly once, but
English markers confused group source positions with English word numbering or
omitted positions. The new guard correctly prevented acceptance. The opening's
first attempt also had invalid occurrence coverage; that was corrected by repair.

Compared with prior real-source failures, responses in this small sample are much
faster and format-compliant. Prompt/context/concurrency changed together, so this
is not an isolated causal proof or a claim of full-import reliability. Remaining
hint/index quality still blocks two cases.

A focused next design to consider is using sentence source-token IDs consistently
for both hint groups and English spans, then generating display markers locally.
That would remove the model's second one-based hint-group numbering system.
Alternatively, translation and hint/alignment completion could be tracked separately
so display metadata failures do not discard a usable sentence translation.
