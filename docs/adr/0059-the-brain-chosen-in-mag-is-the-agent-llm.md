# ADR-0059 · The brain chosen in mag is the agent's LLM (P-053)

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0059). Problem P-053.

## Decision

The brain chosen in mag is the agent's LLM: it is seeded at start (if the vendor has no LLM nor active profile) and synchronized when a brain is connected or chosen, with the profile's caps. The agent's calls go through MultiAgentG `/v1`, which centralizes profile selection, bands, failover, tool calling, token, call, iteration and time limits, accounting, traceability and the model that answered.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 keeps the goal and supersedes the reading of a single LLM with no failover: the band failover of P-053 exists, and a money budget is added when reliable prices exist — until then, token, call, time and iteration limits.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:216-219` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0059 (the verdict, the status it becomes and the condition that comes with it).
