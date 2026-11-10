# ADR-0035 · Rate limits and discovery restrictions

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0035). The source says these decisions were covered by tests and changed in one line.

## Decision

Rate: 10 per minute on `/api/brains/connect` and `/api/investigar`; discovery does not go out to link-local addresses (169.254/16, fe80::/10) and does not follow redirects. The key is not sent over http to a public host. An HTTP-only public host may keep its non-sensitive configuration as incomplete/insecure, but for that destination the key is neither sent nor persisted: a warning alone is not enough.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries the correction: an HTTP-only public host is not an implicit consent to send or persist the key.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:147-149` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0035 (the verdict, the status it becomes and the condition that comes with it).
