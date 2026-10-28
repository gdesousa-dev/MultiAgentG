# ADR-0013 · Nothing in the repo says something is a copy of another project

- **Status:** in force
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner

## Context

One of the project's closed decisions ("Decisiones cerradas (no reabrir sin motivo)"). The source does not record the problem it answered.

## Decision

Nothing in the repo says that something is a copy of another project. Legal exception: the copyright and license notices of third parties in `LICENSE`, `LICENSES/`, `THIRD_PARTY_NOTICES.md`, the two-line headers and the `LICENSE` files of `vendor/`.

## Consequences

It is a closed decision: it is not reopened without a reason. The CI origin gate (`scripts/gate_origenes.py`) checks it (`AGENTS.md:93-98`).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:53-56` at the base commit `4247b06d`.
- `AGENTS.md:93-98` at the base commit `4247b06d`.
- First recorded in commit `dc886d81` (2026-09-30): evidence of the date.
