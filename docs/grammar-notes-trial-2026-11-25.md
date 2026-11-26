# Optional grammar-note trial — 25 November 2026

## Behavior

Optional grammar_note is stored separately from the English gloss and alignment ranges.
Holding Option shows it below the current hint; it follows all members of a shared unit,
is not highlighted as English, and is hidden in full-translation mode. Old records omit
the field. No database migration or provider/budget change. Manual meaning/full-translation
edits remove stale notes along with stale alignment; unchanged saves preserve notes.

German hint requests now include bounded, locally parsed source evidence: exact whitespace
occurrence IDs, lemma, POS, morphology, dependency and head occurrence IDs from the existing
pinned spaCy model. Predictions are explicitly fallible, not authoritative. Model loading
is lazy/thread-safe; no source payload is cached. Long inputs, unsupported languages or
parser failures omit evidence while allowing hints to continue. Notes are optional, limited
to 180 characters, and intended for useful constructions rather than labels on every word.

The wire validator rejects notes on an unclear source group. Binding suppresses all notes
in a sentence containing source_issue and suppresses contraction claims when the selected
source contains no recognized contracted form/apostrophe. This bounded guard targets observed
English-to-German grammar leakage; it is not a comprehensive linguistic validator. Normal
semantic outputs use semantic-hints-v2; explicit Improve learning hints can upgrade older
v1 annotations. Raw NMT evidence remains separate; manual annotations stay protected.

## Limitations

Generated notes can contain grammatical errors. Automatic captions can also misrepresent the source. Review explanations before relying on them.
