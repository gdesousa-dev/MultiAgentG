# ADR-0027 · The original canvas lock, verified by hash

- **Status:** in force
- **Date:** 2026-09-30 · **Decides:** owner

## Context

One of the owner's decisions of the cloud session of 2026-09-30.

## Decision

The canvas lock is the original one, verified by hash against its manifest («usa el lock original verificado por hash contra el manifiesto»).

## Consequences

On 2026-10-01 the owner allowed updating the vulnerable parts of the lock (without major jumps), recording it in its manifest ([ADR-0054](0054-no-dependabot-ci-audits-dependencies.md)).

## Alternatives discarded

A lock regenerated with today's registry; the source gives no reason.

## Sources

- `MEMORIA.md:71` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:89-91` at the base commit `4247b06d`.
- `MEMORIA.md:121-122` at the base commit `4247b06d`.
