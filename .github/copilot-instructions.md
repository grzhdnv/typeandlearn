# TypeAndLearn review instructions

Trace changed behavior through callers, stored data, and user workflows.
Prioritize security, privacy, data loss, correctness, concurrency, and regressions.
Give a concrete failure scenario, affected code, impact, and focused fix. Use
one comment per root cause. Omit speculative or cosmetic findings, distinguish
new regressions from existing issues, and only cite checks with available results.

## Project context

TypeAndLearn is a language-learning typing app using FastAPI (Python 3.14),
SolidJS (Node 22), and SQLite/PostgreSQL 18. Use current code, tests, and
`docs/roadmap.md`; treat historical evaluations and `archive/` as context.

## Security and privacy

- Verify owner isolation across API, queries, caches, logs, jobs, vocabulary,
  export, and deletion. Derive identity from authentication or a trusted claimed
  job. Local-mode shortcuts must never bypass JWT or Cloudflare Access in
  deployed modes. Check issuer, audience, signature, and expiry as applicable.
- Protect secrets, tokens, and learning content from telemetry, errors, and
  unauthorized access. Account-private request logs must retain owner scoping
  and deletion behavior. Use synthetic fixtures; never quote sensitive values.
- Treat URLs, captions, uploaded text, provider responses, and client fields as
  untrusted. Preserve SSRF checks on every destination and redirect, limits on
  bytes/time, safe rendering, and safe subprocess arguments.
- Keep dependencies necessary and locked. Flag insecure versions, accidental
  reintroduction of unused packages/provider extras, incompatible runtime
  upgrades, overly broad permissions, or unsafe workflow triggers.

## Persistence and durable processing

- Persist original source before optional NLP/AI work. Preserve text, progress,
  vocabulary counts, shared definitions, and explicit user corrections across
  retries, reloads, edits, migrations, and deletion of related records.
- Check stable work identity, atomic claims, lease expiry, transactional fencing,
  and input revisions. A stale worker must not publish after deletion or overwrite newer data. Preserve
  provider receipts after lease loss; require explicit acknowledgement before
  replaying an ambiguous dispatch that could duplicate a charge.
- Keep per-stage checkpoints and independent optional work. Explicitly distinguish
  pending, available, partial, retryable, blocked, and uncertain outcomes.
  Original practice must work offline with no provider credentials.
- Verify migrations on SQLite and PostgreSQL, including populated legacy data,
  reversibility where safe, constraints, and concurrent initialization.

## Language and practice behavior

- Preserve source wording and saved translations. Validate AI output locally.
  Maintain exact source occurrence IDs, repeated words, many-to-many links, and
  explicit alignment gaps. Never overwrite manual edits with stale generation.
  Synthetic output checks do not demonstrate linguistic correctness.
- Preserve shared quotas, cost and character accounting, bounded retries, and
  approved provider routing. Avoid unbounded fan-out or automatic paid fallback.
- Follow `docs/behavior-spec.md`. Keep typing reduction deterministic, compare
  NFC-normalized graphemes, handle IME and native replacement, and preserve
  navigation, completion, reset, and save/reload behavior. Review keyboard
  access, focus handling, screen-reader feedback, and narrow-screen layouts.

## Verification

- Look for relevant regressions in `tests/backend`, `tests/postgresql`,
  `tests/frontend`, and `tests/e2e`. Favor focused tests for material changes.
- Use `npm run check`, `npm run check:ci`, and `npm run audit:dependencies`
  for manifest/lock changes. Inspect CI and dependency review results. Use
  disposable databases and synthetic fixtures without live provider calls.
  Treat missing or failing checks as explicit limitations.
