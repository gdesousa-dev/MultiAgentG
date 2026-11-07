# ADR-0030 · Default limits for brain profiles, request bodies and the vault

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0030). The source says these decisions were covered by tests and changed in one line.

## Decision

Default limits of a brain profile: `timeout_s = 300`, `max_tokens = 4096`; body cap 32 MiB; vault: 5 attempts, a 30 s lockout that doubles up to 900 s; discovery does not follow redirects.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: the values stay configurable and validated inside safe ranges; an invalid value is an explicit error, not a silent fix; discovery does not follow redirects.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:136-138` at the base commit `4247b06d`.
- First recorded in commit `c983429d` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0030 (the verdict, the status it becomes and the condition that comes with it).
