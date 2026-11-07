# ADR-0055 · The desktop window starts the engine with a private token

- **Status:** accepted (with the transport replaced by [ADR-0077](0077-the-session-token-travels-through-a-private-ephemeral-channel.md))
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agent under the owner's order of 2026-10-05: «tener una aplicación de escritorio funcional con todas las funcionalidades andando, arregla todos los problemas en curso y ejecución de los planes pendientes hasta que quede todo listo para hacer la primera prueba de instalación». Where a decision was pending, the agent took the option recorded here and left it with a test; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0055).

## Decision

The desktop window (`desktop-tauri`) starts the engine with a free port and a random ephemeral token. The token travels only through a private channel between the window and the engine ([ADR-0077](0077-the-session-token-travels-through-a-private-ephemeral-channel.md)): the child's environment, argv, disk, page-visible scripts and logs are rejected as transport. The window loads the server's own interface (`/static/`, same origin: no CORS), a Windows job object kills the engine and its grandchildren on close, and there is a single window per user.

## Consequences

It changes in a few lines. The owner accepted it on 2026-11-07 in part: the free local port, the random ephemeral token, the same-origin interface, the absence of unnecessary CORS, the single window per user and the kill on close stay; the transport is replaced by [ADR-0077](0077-the-session-token-travels-through-a-private-ephemeral-channel.md). The approval credential is different from the session token.

## Alternatives discarded

The server injecting the token into `index.html`: any local process, the agent included, could read it.
- The child's environment and argv as transport: the agent reads the environment and the process list shows argv (P-075, P-092); rejected by the owner on 2026-11-07 in favour of the private channel.

## Sources

- `MEMORIA.md:194-200` at the base commit `4247b06d` (section heading and the owner's order).
- `MEMORIA.md:202-208` at the base commit `4247b06d`.
- First recorded in commit `ca16b29a` (2026-10-05): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0055 (the verdict, the status it becomes and the condition that comes with it).
