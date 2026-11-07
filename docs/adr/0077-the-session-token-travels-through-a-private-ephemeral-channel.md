# ADR-0077 · The session token travels through a private ephemeral channel

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

ADR-0055 recorded how the desktop window starts the engine — a free local port, a random
ephemeral token, the same-origin interface, one window per user, and the engine and its
descendants killed on close — and the owner kept all of that on 2026-11-07
(`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0055). What
he rejected was the transport: the token travelled through the child's environment and
through the window's initialization script. The same decision takes the token out of disk,
`.env`, environment, argv, page-visible scripts and logs (Part 2, row P-075). The evidence
of P-075 is that a path assembled at run time still reads the state's `.env`, which
carries the token, and everything the agent reads goes to the remote LLM; P-092 adds that
`ps` and `/proc/<pid>/cmdline` show the `--auth-token` flag. Spec 009 r1 executes the fix.

## Decision

- The token travels through a private channel between the window's process and the
  engine's: generated on each start, ephemeral, and never written to disk, to the
  environment, to argv, to a page-visible script or to a log. An inherited file descriptor
  or a pipe is a possible example, not an instruction: the implementation adapts to the
  real Tauri, Windows and Linux lifecycle.
- `/api/confirmaciones` and `/api/modos` take a different credential — the approval
  credential — bound to the instance, with the minimum scope, not a substitute for the
  general token, not reused between starts, and invalidated on close.
- The installer and any other launcher use the same channel: `MAG_AUTH_TOKEN` and
  `--auth-token` are not the transport of the session token.
- ADR-0046 keeps `prctl(PR_SET_DUMPABLE, 0)` as defense in depth for the rest of the
  sensitive data, and it no longer has to clean an environment variable that no longer
  carries the token.
- What the channel cannot cover is documented, not hidden: the terminal of an agent that
  assembles a path at run time (`python -c`, `awk`) cannot be closed completely
  (`docs/specs/009-auth-token-hardening/spec.md:30`).

## Consequences

ADR-0055 stays `accepted` for everything it keeps, and its transport is superseded by this
ADR. Spec 009 r1 (P-075 and P-092) is the revision that implements it; until it runs, the
environment clean-up of ADR-0046 stays as the interim defense it is. The approval
credential is the one the tray of pending confirmations (P-044) and the modes routes use,
so approving one action is not an authorization over the whole session.

## Alternatives discarded

- The child's environment (`MAG_AUTH_TOKEN`) and argv (`--auth-token`): the agent reads the
  environment and the process list shows argv (P-075, P-092); the owner rejected them as
  transport.
- The window's initialization script as the way in: any local process, the agent included,
  could read it (the alternative ADR-0055 already discarded).
- Disk, page-visible scripts and logs: rejected by the same decision, which takes the token
  out of all of them.

## Sources

- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0055, and
  Part 2, row P-075.
- `PROBLEMS.md`, rows P-075 (evidence, plan and verification) and P-092.
- `docs/specs/009-auth-token-hardening/spec.md:15` (the scope of revision r1) and `:30`.
- `docs/adr/0055-desktop-window-starts-the-engine-with-a-private-token.md`: the ADR whose
  transport this one replaces.
- `docs/adr/0046-mag-server-is-not-dumpable.md`: the related defense in depth.
