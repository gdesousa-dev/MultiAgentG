# ADR-0032 · mag uninstall without an agent cleans mag's state

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0032). The source says these decisions were covered by tests and changed in one line.

## Decision

`mag uninstall` without an agent cleans mag's state (without `--purge`, only `mag.lock` and `logs/`); it never deletes the root, the HOME or a git repository.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: a `--purge`-less uninstall takes only `mag.lock` and `logs/`; a wider cleanup needs an express option and shows what it will delete.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:140-141` at the base commit `4247b06d`.
- First recorded in commit `c983429d` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0032 (the verdict, the status it becomes and the condition that comes with it).
