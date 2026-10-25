# ADR-0028 · Execution gate default rules (P-021)

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise. Problem P-021: the execution gate.

## Decision

The default rules that the interface already showed are applied, so `rm *`, `del *` and `Remove-Item *` are deny in any mode; `allow` waives the confirmation only for a whole simple command that is not HIGH; `ask` is «lo que decida el modo»; `preguntar` asks even for `ls`, except the interface's 6 probes; `plan` denies everything that is not a read. A confirmation of the bash route is valid once, for that command and that `cwd`, for 5 minutes.

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:128-134` at the base commit `4247b06d`.
- First recorded in commit `c983429d` (2026-09-30): evidence of the date.
