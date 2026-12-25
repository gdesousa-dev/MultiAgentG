# ADR-0022 · Disable the remote public skills (P-039)

- **Status:** in force
- **Date:** 2026-09-30 · **Decides:** owner

## Context

One of the owner's decisions of the cloud session of 2026-09-30. Problem P-039: remote public skills.

## Decision

The remote public skills are disabled.

Amended 2026-12-22 (owner approval in session, parity rule: only paid-service features stay out): they stay off by default and load only on explicit opt-in from user-supplied URLs, not from a public registry, through the execution gate and with the same provenance checks as any remote content; local and project skills keep loading.

## Consequences

Only the user's local skills and the project's skills are loaded by default; a remote skill loads only on explicit opt-in from a user-supplied URL.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:71` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:76-77` at the base commit `4247b06d`.
