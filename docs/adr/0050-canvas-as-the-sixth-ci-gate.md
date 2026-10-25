# ADR-0050 · Canvas as the sixth CI gate (P-046)

- **Status:** in force
- **Date:** 2026-10-01 · **Decides:** owner

## Context

One of the owner's decisions of 2026-10-01 (section "puesto local"). Taken in the cloud session. Problem P-046.

## Decision

The canvas runs in CI as the sixth gate: job `canvas` in `tests.yml` with Node 24.14.1 pinned (`npm ci`, typecheck and vitest).

## Consequences

The agent manual and the docs move to six gates. The same day the dependency audit became the seventh gate ([ADR-0054](0054-no-dependabot-ci-audits-dependencies.md)).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:93` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:106-108` at the base commit `4247b06d`.
- `AGENTS.md:105` at the base commit `4247b06d`. It says "decisión del dueño, 2026-10-01".
