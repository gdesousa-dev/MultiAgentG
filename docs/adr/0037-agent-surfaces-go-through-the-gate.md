# ADR-0037 · Agent surfaces go through the gate

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise.

## Decision

Surfaces: `/api/mcp/test`, stdio MCP, command hooks and skill commands go through the gate; a hook that is not allowed is not launched and does not block the operation.

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line. With `preguntar`/`automatico`, a stdio MCP from the UI needs `bypass` or an allow rule until there is a confirmations screen (P-044).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:152-155` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
