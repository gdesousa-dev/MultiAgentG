# ADR-0012 · The installer installs the third-party CLIs the configuration needs, asking first

- **Status:** in force
- **Date:** 2026-09-22 · **Decides:** owner

## Context

One of the project's closed decisions ("Decisiones cerradas (no reabrir sin motivo)"). The source does not record the problem it answered. It revokes, on 2026-09-22, the earlier decision that the installer does not install third-party CLIs ([ADR-0005](0005-installer-does-not-install-third-party-clis.md)).

## Decision

The installer does install the third-party CLIs the configuration needs (e.g. Ollama), asking before each CLI.

## Consequences

It is a closed decision: it is not reopened without a reason. It supersedes [ADR-0005](0005-installer-does-not-install-third-party-clis.md).

## Alternatives discarded

Not installing third-party CLIs, the revoked decision ([ADR-0005](0005-installer-does-not-install-third-party-clis.md)); the source gives no reason.

## Sources

- `MEMORIA.md:52` at the base commit `4247b06d`.
- `AGENTS.md:105` at the base commit `4247b06d`.
