# ADR-0064 · Installer changes are tested by running them on Windows PowerShell 5.1

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test. The installer phases, really run with Windows PowerShell 5.1 and a fake profile, brought out what the text tests did not see: F1 with a local source did not copy, F3 aborted because `uv` writes to stderr, and F6 wrote an invalid `brains.toml` (the comma operator binds tighter than `+`).

## Decision

Lesson that stays as a repo rule: every change in `install-mag.ps1` is tested by running it on Windows PowerShell 5.1, not only by reading it.

## Consequences

It changes in a few lines; the owner can validate it or revert it.

## Alternatives discarded

Checking the installer only by reading it (text tests): they did not see these failures.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:248-253` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
