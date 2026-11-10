# ADR-0037 · Agent surfaces go through the gate

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0037). The source says these decisions were covered by tests and changed in one line.

## Decision

Surfaces: `/api/mcp/test`, stdio MCP, command hooks and skill commands go through the gate; a hook that is not allowed is not launched and does not block the operation.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: through the gate: `/api/mcp/test`, MCP stdio, command hooks, skill commands, MCP tools by name, custom ACP commands, sensitive automation actions, and any shell or subprocess the agent starts; an unauthorized hook does not run (accessory: skip and log; load-bearing: stop the operation); irreversible actions are always authorized before running. With `preguntar`/`automatico`, a stdio MCP from the UI needs `bypass` or an allow rule until there is a confirmations screen (P-044).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:152-155` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0037 (the verdict, the status it becomes and the condition that comes with it).
