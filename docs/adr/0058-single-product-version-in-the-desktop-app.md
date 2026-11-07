# ADR-0058 · A single product version in the desktop app (P-037)

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0058). Problem P-037: a single version.

## Decision

The desktop app carries the product version in `tauri.conf.json`, `Cargo.toml` and `Cargo.lock`, and a test compares them. No number is frozen: one current, coherent version across Tauri config, `Cargo.toml`, `Cargo.lock`, Python metadata, installers, Linux packages, server info and artifacts/releases, proven by a test; a canonical version source may be defined if it fits the repo (a possible design, not an imposition).

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 drops the fixed number `6.2.56`: the version is whatever is current, as long as every place that shows it shows the same one and a test proves it.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:214-215` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0058 (the verdict, the status it becomes and the condition that comes with it).
