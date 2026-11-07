# ADR-0060 · No telemetry or third-party traffic in the canvas

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0060).

## Decision

No telemetry nor traffic to third parties in the canvas: it does not ask for consent nor offer to turn it on, it does not query the npm registry, it does not load Google Fonts nor remote logos.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 carries a condition: no telemetry and no unnecessary remote resources in the canvas: no Google Fonts, no remote logos, no npm registry query during use, no external analytics and no prompt to turn our own telemetry on; a connection the user expressly asks for to a provider, browser, MCP or service is allowed, goes through the corresponding policy and shows its destination. Four screens measured: zero requests outside 127.0.0.1.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:220-223` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0060 (the verdict, the status it becomes and the condition that comes with it).
