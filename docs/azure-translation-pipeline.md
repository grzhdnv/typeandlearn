# Azure sentence translation and local German hints

Implemented 12 November 2026. This follows the fixed-chunk pilot; it does not translate
isolated chunks or ask an LLM to invent their glosses/alignment.

## Configuration

To enable Azure, set `TRANSLATION_PROVIDER=azure`. German source
sentences and generated German exercise translations use Azure standard/general NMT,
with one full-sentence request and `includeAlignment=true`. Metadata, vocabulary support
and exercise source generation retain their existing services. Other source languages
retain the existing LLM path. The shipped example keeps `llm` as the portable default;
Azure credentials, region and opt-in selection remain host-specific.

`AzureTranslationService` reserves character capacity, privately audits the request without
headers, translates, caches the raw successful response, and derives hints locally through
a separate German dependency parser. Sentence boundaries/intake are unchanged. A single
raw cached translation can be reprocessed by changed grouping rules without another call.
Concurrent identical sentences wait for the same cached result rather than dispatching
again. A genuinely unknown timeout/crash outcome retains its reservation and blocks
automatic replay; there is no automatic LLM/paid fallback.

Original translations and locally generated hints are persisted through the existing
leased worker. Generated exercise translations use the same Azure engine. Already saved
sentences/corrections are skipped, and old hint payloads remain readable. Optional hint
jobs can reuse Azure's raw cache; a different manually saved translation requires review
before replacing its hints.

## Alignment and review policy

- Fixed noun/preposition/verb-particle rules operate over pinned local German parsing.
- Groups sharing English characters are merged; an unmapped English word between known
  groups broadens their combined source phrase instead of guessing individual ownership.
  This fixes the pilot's missing `in` before `the world`.
- Partial alignment retains useful groups; unlinked groups have explicit unavailable
  metadata and no invented gloss. Empty/malformed alignment marks local groups unavailable
  rather than presenting the whole sentence as a word hint. Practice keeps the full
  translation shortcut and permits manual completion of unavailable hints.
- Source occurrence IDs survive JSON storage and normalization and are honored by the
  typing interface. For `Er ruft an der Tür an.`, the `ruft … an` hint points to the final
  particle, while the earlier `an` belongs to `an der Tür`. Legacy hints retain their
  existing word-based behavior.
- The recognized `auf dem Schlauch stehen` exception rejects the observed literal hose
  translation and stops the job for review after one attempt. Other completed sentences
  remain saved. Raw provider evidence is cached, so review/retry does not resend that
  known response. This is a small explicit guard, not comprehensive idiom detection or
  proof of semantic correctness; literal-vs-idiomatic ambiguity may require a person.
- Current Azure chunk mode is German-only and accepts BMP input. Astral Unicode alignment
  needs a separately verified offset contract. Parser mistakes, unknown idioms and
  translation/reference ambiguity remain possible.

## Character accounting and privacy

An additive `0010_nmt_characters` migration adds reserved/metered character fields and a
request fingerprint to existing content-free provider calls. Azure consumes zero LLM
ledger tokens; character limits are separate. Global UTC-month application ceiling:
`AZURE_MONTHLY_CHARACTER_LIMIT=100000` by default (cannot exceed 2,000,000); per sentence
`AZURE_REQUEST_CHARACTER_LIMIT=5000`. These are application ceilings, not a query of the
provider account's remaining free balance. Historical standalone pilot reservations remain
in their own experiment ledger. Provider quotas/billing still apply.

Reservations precede dispatch and remain conservative on errors/unknown usage. Azure
429 cooldown is honored, active lease/source checks continue during waiting, redirects
are disabled, and credentials go only in headers to an approved Microsoft Translator
HTTPS endpoint. Private request/response logs remain owner-scoped and included in export.
Account erasure removes private content and anonymizes character reservations, clearing
the source fingerprint while preserving the global quota total.
