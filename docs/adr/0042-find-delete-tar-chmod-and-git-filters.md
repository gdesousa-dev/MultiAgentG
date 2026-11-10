# ADR-0042 · find -delete, tar, chmod and git filters in the gate

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0042). The source says these decisions were covered by tests and changed in one line. Fifth batch of the session.

## Decision

`find … -delete` is treated as `rm -r` of its roots: the default rule `rm *` deny denies it in all modes. `tar cf prod/a.tar` counts as a write in `prod`; `chmod` counts as a write. Git filters are annulled except `lfs` with the exact git-lfs commands; a driver name with `=` makes the git launch be rejected (a visible 500, only in a hostile repo).

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: `find … -delete` as a recursive delete of its roots, `tar` creating a file as a write, `chmod` as a modification, git filters off except git-lfs with the exact commands, malformed or ambiguous drivers rejected; the analysis weighs effects, normalized paths and cwd, not only the first word.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:174-179` at the base commit `4247b06d`.
- First recorded in commit `862bd6a0` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0042 (the verdict, the status it becomes and the condition that comes with it).
