# ADR-0076 · Local automations are official functionality

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

ADR-0063 hid «Automate» because, at that time, the server had no automations service (404
to every `/api/automation/*`). That premise was reversed on 2026-10-05 by the owner's
order and by commit `6401ea58`: `mag server` mounts the vendored service under
`/api/automation` (`src/multiagentg/infrastructure/automatizaciones/servicio.py:47` and
`:188-196`) with the session token and SQLite in the state folder,
`AUTOMATIONS_SERVICE_PRESENT = true`, and the canvas offers "Automate" again
(`PROBLEMS.md`, row P-103). The owner rejected ADR-0063 on 2026-11-07
(`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0063) and
decided what the functionality is.

## Decision

Automations are official functionality of MultiAgentG, offered in local mode:

- "Automate" is shown when the service is available, and the canvas says clearly when the
  service is off: the flag `AUTOMATIONS_SERVICE_PRESENT`
  (`vendor/agent-canvas/src/manifests/automation-interface.ts`) stops being a product
  switch and becomes the availability signal.
- the routes, the shortcut, the creation, the scheduling and the history stay.
- the data lives in SQLite in the state folder, inside the separation of ADR-0057.
- the execution limits apply, and the cap in money is added when P-053 has reliable
  prices.
- every automation action goes through the execution gate (ADR-0037), and a sensitive one
  is authorized before running.
- the data is recovered after a restart, and the acceptance test is the end-to-end run of
  P-103 from "Automate", with the built canvas.

## Consequences

ADR-0063 is left `superseded` for traceability; what remains of it is the code and its
tests, which keep the service behind one constant. P-103 stops waiting on a product
decision and only needs the run. Every surface that the service offers goes through the
gate, which is the rule of ADR-0037 and not an exception for automations.

## Alternatives discarded

- Keeping "Automate" hidden (ADR-0063): its premise is gone, and hiding a working function
  is not the answer to a service that has to be integrated in phases.
- Deleting the automation code (148 files and 352 translation keys): already tried and
  reverted by the owner's order, because the service that supports it exists and can be
  integrated in local mode.
- A remote or cloud automation backend: no paid service becomes a requirement, so the local
  mode is the one offered.

## Sources

- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0063, and
  Part 2, row P-103.
- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md:12-25` (criteria 1, 2
  and 5).
- `src/multiagentg/infrastructure/automatizaciones/servicio.py:47` and `:188-196`.
- `vendor/agent-canvas/src/manifests/automation-interface.ts`: the
  `AUTOMATIONS_SERVICE_PRESENT` flag.
- `PROBLEMS.md`, row P-103 (the integration of 2026-10-05 and what is left of it).
- `docs/adr/0063-canvas-hides-the-automations.md`: the ADR this one replaces.
