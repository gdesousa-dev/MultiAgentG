# ADR-0041 · Bypass mode still asks nothing

- **Status:** superseded by [ADR-0075](0075-bypass-drops-the-confirmations-not-the-barriers.md)
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could write the wiring, while the owner had not decided it. The owner rejected it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0041): `bypass` waives the interactive confirmations, not the barriers. Fourth batch of the session.

## Decision

`bypass` still asks nothing, not even for the git forms that run code.

## Consequences

Rejected on 2026-11-07 and replaced by [ADR-0075](0075-bypass-drops-the-confirmations-not-the-barriers.md): `bypass` runs the operations the policy allows without interactive confirmations, while the structural barriers stay. Kept for traceability; it is not deleted.

## Alternatives discarded

None discarded. The alternative the agent proposes for the owner: `deny` by default only for those forms (in the structural guard, so as not to block `git config user.name`), plus `edit */.git/config deny` and `edit */.git/hooks/* deny`, which can now be applied to the terminal (P-078).

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:169-173` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0041 (the verdict, the status it becomes and the condition that comes with it).
