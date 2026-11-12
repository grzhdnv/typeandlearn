# Translation first, optional hints

Implemented 11 November 2026. This supersedes the source-span pilot as the normal
processing design; existing saved translations and annotations remain intact.

- Each original sentence gets one focused translation-only request, saved immediately.
  Generated exercise drafts also receive independent translation-only requests.
- Hint groups use source occurrence IDs and a plain English gloss for the whole group.
  The model supplies no English word alignment or display markers. Existing saved
  marked hints remain readable; new plain hints highlight the whole source/English group.
- Hints use the existing durable job table, independently of text-processing status.
  At the successful translation checkpoint the source hints are queued; generated
  hints are queued after exercises are saved. No migration or startup backfill.
- Opening Practice explicitly requests/promotes the current sentence and two ahead
  once translations exist. It never waits for inference to render or accept typing.
  Polling shows arrivals without resetting the typing session; saved hints are reused.
- Queue priority: interactive hint jobs, source-enrichment jobs, idle background hints.
  Source workers serve interactive hints between completed translation requests.
  Already in-flight calls/capacity waits finish normally; this is cooperative priority,
  not provider request cancellation. One hint job at a time per text.
- Requests deduplicate transactionally. A malformed hint response gets the existing
  bounded format repair, then a separate failed hint status and explicit Retry hints.
  It cannot fail a completed translation or require retranslating the source.
- Publishing checks the current owner, source, translation and absence of saved hints
  under a lock, changing only the hint field. A stale result is discarded.
- Existing provider budgets, local-minute pacing, free routing and accounting stay in force.
  Translation cache provenance includes `:translation-only-v1`; hints persist on sentences.
