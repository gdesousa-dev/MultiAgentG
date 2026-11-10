# ADR-0063 · The canvas does not offer automations

- **Status:** superseded by [ADR-0076](0076-local-automations-are-official-functionality.md)
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test. At that time the server had no automations service (404 to every `/api/automation/*`); that premise was reversed on 2026-10-05 (`6401ea58`), so this ADR no longer describes the product.

## Decision

`hasAutomationInterface()` is false, so «Automate», its routes, its shortcut and the calls that failed on every screen disappear; the «Getting started» list does not propose scheduling tasks nor joining the community's Slack (an outside link). The code and its tests stay in: turning it back on means changing the constant `AUTOMATIONS_SERVICE_PRESENT` (`vendor/agent-canvas/src/manifests/automation-interface.ts`).

## Consequences

Rejected on 2026-11-07, its premise already obsolete: the service is integrated and the automations are official functionality. Replaced by [ADR-0076](0076-local-automations-are-official-functionality.md). Kept for traceability; it is not deleted. The service that supports automations exists and can be integrated in local mode (P-103; the owner's decision: integrate it in a phase of its own or keep them hidden).

## Alternatives discarded

Deleting the code entirely (148 files and 352 translation keys): it was tried and reverted by the owner's order, because the service that supports it exists and can be integrated in local mode.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:237-247` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0063 (the verdict, the status it becomes and the condition that comes with it).
