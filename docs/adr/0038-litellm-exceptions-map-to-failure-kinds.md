# ADR-0038 · LiteLLM exceptions map to failure kinds

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0038). The source says these decisions were covered by tests and changed in one line.

## Decision

LiteLLM: every exception is mapped to its `FailureKind` (a dropped connection → UPSTREAM); the cap of the model probe is 4 MiB.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: each exception maps to a stable `FailureKind`; auth, rate limit, quota exhausted, timeout, context exceeded, provider overloaded, upstream, invalid request, permission and internal error are distinguished when the provider allows it; a dropped connection is UPSTREAM; the model probe is capped at 4 MiB; visible errors carry no secrets, sensitive headers or unnecessary provider content.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:156-157` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0038 (the verdict, the status it becomes and the condition that comes with it).
