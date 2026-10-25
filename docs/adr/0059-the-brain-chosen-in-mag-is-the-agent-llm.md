# ADR-0059 · The brain chosen in mag is the agent's LLM (P-053)

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test. Problem P-053.

## Decision

The brain chosen in mag is the agent's LLM: it is seeded at start (if the vendor has no LLM nor active profile) and synchronized when a brain is connected or chosen, with the profile's caps.

## Consequences

It changes in a few lines; the owner can validate it or revert it. The agent talks to a single LLM: without band failover nor a money cost cap (still open).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:216-219` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
