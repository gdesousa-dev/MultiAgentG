# ADR-0056 · The server root and --app open /static/

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0056).

## Decision

The server root and `--app` lead to `/static/`, not to `/static/index.html`.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 carries a condition: the root and `--app` open the route the canvas router recognizes, keeping `/static/` while the real build tests prove it correct: the canvas opens, the routes reload, no blank window, no directory listing and no escape from the served resources.

## Alternatives discarded

`/static/index.html`: the canvas router does not recognise that route (empty window).

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:209-210` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0056 (the verdict, the status it becomes and the condition that comes with it).
