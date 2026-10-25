# ADR-0060 · No telemetry or third-party traffic in the canvas

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test.

## Decision

No telemetry nor traffic to third parties in the canvas: it does not ask for consent nor offer to turn it on, it does not query the npm registry, it does not load Google Fonts nor remote logos.

## Consequences

It changes in a few lines; the owner can validate it or revert it. Four screens measured: zero requests outside 127.0.0.1.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:220-223` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
