# ADR-0035 · Rate limits and discovery restrictions

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise.

## Decision

Rate: 10 per minute on `/api/brains/connect` and `/api/investigar`; discovery does not go out to link-local addresses (169.254/16, fe80::/10) and does not send the key over http to a public host (it warns and creates the profile anyway).

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:147-149` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
