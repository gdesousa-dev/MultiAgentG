# ADR-0021 · Wire the confirmation controls (P-021)

- **Status:** in force
- **Date:** 2026-09-30 · **Decides:** owner

## Context

One of the owner's decisions of the cloud session of 2026-09-30. Problem P-021: the confirmation controls.

## Decision

The confirmation controls are wired: the bash route of the vendored server goes through the project's own classifier and respects the chosen mode.

## Consequences

The UI stops promising something that is not applied.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:71` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:73-75` at the base commit `4247b06d`.
