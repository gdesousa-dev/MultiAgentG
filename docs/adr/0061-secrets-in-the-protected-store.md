# ADR-0061 · Secrets in the protected store (P-030)

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test. Problem P-030: without a key for `OH_SECRET_KEY` the vendor stored in clear and `/api/settings` answered 503.

## Decision

`mag server` generates a key for `OH_SECRET_KEY` and stores it with DPAPI (0600 outside Windows). Provider keys go to the same kind of store (`mag secreto guardar`, through standard input) and the server loads them at start: `.env` and `setx` are out.

## Consequences

It changes in a few lines; the owner can validate it or revert it.

## Alternatives discarded

`.env` and `setx`, which are out. The vault with a master password is not used for this because it breaks the unattended start.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:224-229` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
