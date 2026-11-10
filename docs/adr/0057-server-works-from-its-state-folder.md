# ADR-0057 · The server works from its state folder

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0057).

## Decision

The server works from its state folder (`MULTIAGENTG_HOME` or `~/.multiagentg`): conversations without a folder land in `<estado>/workspace/project/<id>`.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 carries a condition: the server works from `MULTIAGENTG_HOME` or `~/.multiagentg`, with config, secrets, databases, logs, worktrees, automations, workspaces and temporaries separated; conversations without an explicit folder go to a managed workspace under the state folder; working from the state folder grants the agent no automatic access to config or secrets.

## Alternatives discarded

Landing wherever the server was launched; the source gives no reason.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:211-213` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0057 (the verdict, the status it becomes and the condition that comes with it).
