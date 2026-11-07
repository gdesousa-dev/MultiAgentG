# ADR-0036 · Tools the server does not register are ignored with a warning

- **Status:** superseded by [ADR-0074](0074-a-tool-the-server-does-not-register-degrades-explicitly.md)
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could write the wiring, while the owner had not decided it. The owner rejected it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0036): a degradation that only reaches the log is not an explicit degradation.

## Decision

A tool that the server does not register is ignored with a warning in the log (not 422), so as not to break profiles saved with the browser.

## Consequences

Rejected on 2026-11-07 and replaced by [ADR-0074](0074-a-tool-the-server-does-not-register-degrades-explicitly.md): the degradation is explicit — the profile loads, the tool is marked unavailable, it is not offered to the model, the interface shows the incompatibility, a task that depends on it cannot fake success, an adapter applies if one exists, and the rest of the profile keeps working. Kept for traceability; it is not deleted.

## Alternatives discarded

Answering 422, which would break profiles saved with the browser.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:150-151` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0036 (the verdict, the status it becomes and the condition that comes with it).
