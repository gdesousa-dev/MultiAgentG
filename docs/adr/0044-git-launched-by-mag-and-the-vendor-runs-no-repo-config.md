# ADR-0044 · The git that mag and the vendor launch runs no repository config

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise.

## Decision

The vendor's git and mag's carry `-c` options that turn off `core.fsmonitor`, hooks, `diff.external`, `textconv`, `protocol.ext` and `core.gitProxy`.

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line. The conversations' worktrees no longer run hooks, not even the user's legitimate ones. Network git stays open (P-090); filters are annulled except git-lfs (P-089).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:184-187` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
