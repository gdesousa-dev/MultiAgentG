# ADR-0028 · Execution gate default rules (P-021)

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0028). The source says these decisions were covered by tests and changed in one line. Problem P-021: the execution gate.

## Decision

The default rules that the interface already showed are applied, so `rm *`, `del *` and `Remove-Item *` are deny in any mode; `allow` waives the confirmation only for a whole simple command that is not HIGH; `ask` is «lo que decida el modo»; `preguntar` asks even for `ls`, except the interface's 6 probes; `plan` denies everything that is not a read. A confirmation of the bash route is valid once, for that command and that `cwd`, for 5 minutes.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: confirmations stay single-use, expiring and bound to operation, arguments and cwd.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:128-134` at the base commit `4247b06d`.
- First recorded in commit `c983429d` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0028 (the verdict, the status it becomes and the condition that comes with it).
