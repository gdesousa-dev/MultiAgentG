# ADR-0009 · Hexagonal substance through layer rules R4–R6

- **Status:** in force
- **Date:** 2026-09-18 (first recorded) · **Decides:** owner

## Context

One of the project's closed decisions ("Decisiones cerradas (no reabrir sin motivo)"). The source does not record the problem it answered.

## Decision

The hexagonal substance comes through layer rules R4–R6: ports live next to whoever consumes them and adapters live in `infrastructure`, without the `ports/` + `adapters/` ceremony.

## Consequences

It is a closed decision: it is not reopened without a reason.

## Alternatives discarded

The `ports/` + `adapters/` folder ceremony; the source gives no reason beyond naming it.

## Sources

- `MEMORIA.md:51` at the base commit `4247b06d`.
- `AGENTS.md:105` at the base commit `4247b06d`.
- First recorded in commit `2a047edd` (2026-09-18): evidence of the date.
