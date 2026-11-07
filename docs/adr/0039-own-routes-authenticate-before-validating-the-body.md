# ADR-0039 · Own routes authenticate before validating the body

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0039). The source says these decisions were covered by tests and changed in one line.

## Decision

The project's own routes with a body authenticate before validating it (401, not 422 with the schema), inside the body cap (413 first).

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: the order is size limit, auth, schema, execution, so 413, 401 and 422.

## Alternatives discarded

Answering 422 with the schema before authenticating; the source gives no reason.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:158-159` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0039 (the verdict, the status it becomes and the condition that comes with it).
