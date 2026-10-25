# ADR-0002 · Loopback by default and authentication always on

- **Status:** in force
- **Date:** 2026-09-17 (first recorded) · **Decides:** owner

## Context

One of the project's closed decisions ("Decisiones cerradas (no reabrir sin motivo)"). The source does not record the problem it answered.

## Decision

The server listens on `127.0.0.1` by default and authentication is always on, the most robust enterprise option: our own token, loopback, constant time, `.env` never committed; no third-party cookies; no telemetry to third parties except the configured LLM.

## Consequences

It is a closed decision: it is not reopened without a reason.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:49` at the base commit `4247b06d`.
- `AGENTS.md:105` at the base commit `4247b06d`.
- First recorded in commit `5e285241` (2026-09-17): evidence of the date.
- The telemetry clause is also [ADR-0007](0007-no-telemetry.md).
