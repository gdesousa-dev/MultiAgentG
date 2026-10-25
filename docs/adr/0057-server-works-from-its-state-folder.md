# ADR-0057 · The server works from its state folder

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test.

## Decision

The server works from its state folder (`MULTIAGENTG_HOME` or `~/.multiagentg`): conversations without a folder land in `<estado>/workspace/project/<id>`.

## Consequences

It changes in a few lines; the owner can validate it or revert it.

## Alternatives discarded

Landing wherever the server was launched; the source gives no reason.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:211-213` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
