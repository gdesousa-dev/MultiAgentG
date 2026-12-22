# ADR-0033 · Agents without a verifiable package are left out of the catalog (P-062)

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise. Problem P-062. The owner kept this one pending on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0033 and Part 4).

## Decision

Agent catalog: `hermes`, `dsh` and `grok` are out because they have no verifiable package.

Amended 2026-12-22 (owner approval in session, parity rule: only paid-service features stay out): the three agents are listed as unavailable with the reason until a verifiable package exists, and enter as soon as one does.

## Consequences

It stays `proposed`: the owner keeps it open until the hermes/dsh/grok investigation exists (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 4). Until that report is written, hermes, dsh and grok are not installed, not run, not shown as available, not deleted and not rebuilt, and P-062 stays open. It is covered by tests and changes in one line.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:142-143` at the base commit `4247b06d`.
- First recorded in commit `c983429d` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0033 (the verdict, the status it becomes and the condition that comes with it).
