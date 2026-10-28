# ADR-0055 · The desktop window starts the engine with a private token

- **Status:** proposed
- **Date:** 2026-10-05 (first recorded) · **Decides:** owner, pending: taken by the agent under the owner's order of 2026-10-05, awaiting the owner's validation

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test.

## Decision

The desktop window (`desktop-tauri`) starts the engine with a free port and a random token that travels only through the child's environment and through an initialization script of the window, which acts only on the engine's origin. The window loads the server's own interface (`/static/`, same origin: no CORS), a Windows job object kills the engine and its grandchildren on close, and there is a single window per user.

## Consequences

It changes in a few lines; the owner can validate it or revert it.

## Alternatives discarded

The server injecting the token into `index.html`: any local process, the agent included, could read it.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:202-208` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
