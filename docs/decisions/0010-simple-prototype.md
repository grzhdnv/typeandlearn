# ADR-0010: Single-pass Ultra prototype with editable annotations

Status: Accepted — 31 October 2026

The user requested a simpler prototype and selected Nemotron Ultra as the default, with Groq reserved for future small, fast requests. The prior critic experiments showed false acceptances and false rejections and do not justify a production linguistic approval gate.

Use the explicit free Ultra OpenRouter model with typed tools, reasoning disabled and empty automatic fallback. Generate translations/hints once, and five exercise drafts followed by one annotation call each. Preserve structural occurrence validation, bounded format repair, provider/global quotas, spend caps and transport accounting. Provide owner-scoped saved text corrections and optimistic stale-save protection. Mark new cache entries as structural generation, without implying semantic or expert review.

Retain older critic code/evidence as research; it is outside the normal app path. Saved personal data is preserved, and retries/regeneration remain explicit. Existing exercises survive retry; explicit regeneration publishes a replacement atomically. Groq routing and broader linguistic evaluation are deferred.

This decision supersedes ADR-0005's Groq-first default and automatic fallback choice. ADR-0005's provider transport, accounting and spending rules remain in force. See [implementation and verification](../simple-prototype-2026-10-31.md).
