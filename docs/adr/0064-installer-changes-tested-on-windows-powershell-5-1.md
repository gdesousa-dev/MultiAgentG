# ADR-0064 · Installer changes are tested by running them on Windows PowerShell 5.1

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0064). The installer phases, really run with Windows PowerShell 5.1 and a fake profile, brought out what the text tests did not see: F1 with a local source did not copy, F3 aborted because `uv` writes to stderr, and F6 wrote an invalid `brains.toml` (the comma operator binds tighter than `+`).

## Decision

Lesson that stays as a repo rule: every change in `install-mag.ps1` is tested by running it on Windows PowerShell 5.1, not only by reading it.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 carries a condition: every change to `install-mag.ps1` is proven by running it in real Windows PowerShell 5.1; static tests are complementary, not a substitute; scripts also used with PowerShell 7 get their tests; Linux gets its own matrix for the chosen installation mechanism.

## Alternatives discarded

Checking the installer only by reading it (text tests): they did not see these failures.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:248-253` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0064 (the verdict, the status it becomes and the condition that comes with it).
