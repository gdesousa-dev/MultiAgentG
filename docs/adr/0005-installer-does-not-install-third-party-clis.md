# ADR-0005 · The installer does not install third-party CLIs

- **Status:** superseded by [ADR-0012](0012-installer-installs-needed-third-party-clis-asking-first.md)
- **Date:** 2026-09-17 (first recorded) · **Decides:** owner

## Context

One of the project's closed decisions ("Decisiones cerradas (no reabrir sin motivo)"). The source does not record the problem it answered.

## Decision

The installer does not install third-party CLIs («no instala CLIs terceros»).

## Consequences

Revoked on 2026-09-22 and replaced by [ADR-0012](0012-installer-installs-needed-third-party-clis-asking-first.md): the installer does install the third-party CLIs the configuration needs, asking before each one.

## Alternatives discarded

Not recorded.

## Sources

- `AGENTS.md:105` at the base commit `4247b06d`. It records the revocation: «REVOCADA vieja «no instala CLIs terceros» 2026-09-22».
- First recorded in commit `5e285241` (2026-09-17): evidence of the date.
