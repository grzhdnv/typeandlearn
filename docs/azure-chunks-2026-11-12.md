# Fixed German chunks with Azure — bounded pilot

## Protocol

Standalone `scripts/prototype_azure_chunks.py`, not production integration. Fixed spaCy
3.8.13 / de_core_news_sm 3.8.0 parse with the dependency parser enabled. Rules group base
noun phrases, noun-object prepositions, separable verb particles and auxiliaries; two
explicit idiom entries group stecken/in/Krise and stehen/auf/Schlauch. Remaining tokens
stand alone. Every non-punctuation source token belongs to exactly one chunk. This is a
small deterministic rules prototype over a statistical parse, not a comprehensive idiom
lexicon or universally correct linguistic segmentation.

Three cases: the opening imported news sentence, an invented separable-verb sentence,
and an invented idiom sentence. The request was frozen before dispatch: nine/five/three
chunks respectively, plus the three full sentences = 20 array items. No LLM calls.

Azure standard v3 has no separate DeepL-style context parameter. Therefore the exact
requested independent chunk translations are compared against a separate full-sentence
translation with includeAlignment=true. Array membership is not shared sentence context.
Aligned hints are exact English fragments, not fresh translations; local processing merges
source groups sharing target characters and reports missing links. Target gaps containing
words are never filled by guessing. Contiguous source display words are joined; actual
source/target discontinuities use ellipses. Astral characters are outside this pilot's
alignment-offset contract; BMP German accents are supported.

One request, no retries; <=2000 characters / <=50 items ceiling. Actual usage: **450
reserved and 450 Azure-metered characters**, HTTP 200, **0.580 seconds for the HTTP call**.
This is not an end-to-end latency percentile or a verified billing charge. A reservation
is written before dispatch; failed/uncertain requests cannot silently repeat. Saved results
are reused only against the same frozen parser/rule/input/request packet.

## Observed results

| Source | Independent chunk translation | Full-sentence aligned fragment |
|---|---|---|
| sein Chef | his boss | its boss |
| eine Affäre | an affair | an affair |
| hatte | had | had |
| Sie | They | She |
| bringt … mit | brings with you | will bring |
| steht … auf dem Schlauch | is written on the hose | is on the hose |

The opening full translation is coherent in coordinator inspection. Noun-only eine Affäre
and verb hatte remain separate, avoiding the earlier duplicated-had defect. Independent
chunk translation loses reference for sein Chef; the full sentence resolves company -> its.

The separable-verb full translation preserves the sentence and gives useful She / will bring
hints, while direct fragments introduce They and with you. Freund -> boyfriend is a possible
reading, not established as the uniquely intended sense in this invented context.

The idiom case fails linguistically in both arms: auf dem Schlauch stehen normally means to
be stumped/not understand, but Azure gives a literal hose translation. Recognizing an idiom
boundary does not make the translation service interpret it correctly.

All source groups have some alignment in these three outputs, but the opening full English
has an **unmapped in** before the world. Source coverage therefore does not imply complete
English coverage or correct semantic assignment. No independent/human gold review occurred.

## Conclusion and boundaries

Direct fixed-chunk NMT is not sufficient as the default hint architecture. The full-sentence
translation + alignment arm is the better next prototype based on this small sample, with
explicit missing-alignment handling and a known-idiom dictionary/exception path. Larger
quality evaluation remains necessary; no production acceptance, default-provider switch,
new app jobs, saved annotations or full import resume followed from this test.
