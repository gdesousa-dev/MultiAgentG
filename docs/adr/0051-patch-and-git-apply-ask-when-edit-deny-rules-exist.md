# ADR-0051 · patch and git apply ask when edit deny rules exist (P-095)

- **Status:** in force
- **Date:** 2026-10-01 · **Decides:** owner

## Context

One of the owner's decisions of 2026-10-01 (section "puesto local"). Problem P-095.

## Decision

`patch` without an operand and `git apply` ask for confirmation if there is any `edit … deny` rule, in all modes; without deny rules, as before.

## Consequences

Not recorded.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:93` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:109-110` at the base commit `4247b06d`.
