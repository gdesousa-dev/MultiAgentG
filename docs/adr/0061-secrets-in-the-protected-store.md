# ADR-0061 · Secrets in the protected store (P-030)

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0061). Problem P-030: without a key for `OH_SECRET_KEY` the vendor stored in clear and `/api/settings` answered 503.

## Decision

`mag server` generates a key for `OH_SECRET_KEY` and stores it with DPAPI (0600 outside Windows). Provider keys go to the same kind of store (`mag secreto guardar`, through standard input) and the server loads them at start: `.env` and `setx` are out.

## Consequences

It changes in a few lines. The acceptance of 2026-11-07 carries a condition: Windows: DPAPI; Linux: preferably Secret Service or libsecret, with GNOME Keyring or KDE Wallet integration when available, and 0600 storage only as a documented fallback; provider keys stay out of `.env`, `setx`, persistent variables, logs and command arguments; the ephemeral session credential of P-075 is not kept in this store — generated on each start, it travels through the private channel; the approval credential is different from the ordinary session credential; the concrete library or backend adapts to the existing abstractions.

## Alternatives discarded

`.env` and `setx`, which are out. The vault with a master password is not used for this because it breaks the unattended start.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:224-229` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0061 (the verdict, the status it becomes and the condition that comes with it).
