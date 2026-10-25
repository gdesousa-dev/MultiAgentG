# ADR-0042 · find -delete, tar, chmod and git filters in the gate

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise. Fifth batch of the session.

## Decision

`find … -delete` is treated as `rm -r` of its roots: the default rule `rm *` deny denies it in all modes. `tar cf prod/a.tar` counts as a write in `prod`; `chmod` counts as a write. Git filters are annulled except `lfs` with the exact git-lfs commands; a driver name with `=` makes the git launch be rejected (a visible 500, only in a hostile repo).

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:174-179` at the base commit `4247b06d`.
- First recorded in commit `862bd6a0` (2026-09-30): evidence of the date.
