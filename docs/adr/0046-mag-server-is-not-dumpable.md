# ADR-0046 · mag server is not dumpable

- **Status:** superseded by ADR-0079
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0046). The source says these decisions were covered by tests and changed in one line.

## Decision

`mag server` is not dumpable on Linux (`prctl(PR_SET_DUMPABLE, 0)`). After P-075 the token does not travel in `MAG_AUTH_TOKEN`, so there is no environment variable to clean; if the `prctl` fails the server may start with a visible warning, as long as the token already depends on the private channel of [ADR-0077](0077-the-session-token-travels-through-a-private-ephemeral-channel.md) and not on this defense.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: `prctl(PR_SET_DUMPABLE, 0)` stays on Linux and keeps protecting the rest of the sensitive data in memory; what it no longer has to protect is the token's environment, which P-075 took out of the process.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:190-192` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0046 (the verdict, the status it becomes and the condition that comes with it).
