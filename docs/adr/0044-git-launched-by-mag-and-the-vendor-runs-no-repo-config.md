# ADR-0044 · The git that mag and the vendor launch runs no repository config

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0044). The source says these decisions were covered by tests and changed in one line.

## Decision

The vendor's git and mag's carry `-c` options that turn off `core.fsmonitor`, hooks, `diff.external`, `textconv`, `protocol.ext` and `core.gitProxy`.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: `core.fsmonitor`, hooks, `diff.external`, `textconv`, `protocol.ext` and `core.gitProxy` off; the final solution also isolates global config, system config, credential helpers, `sshCommand`, `askPass`, external commands and network when the operation only needs local metadata; the safe config is applied in the same process launch, to close the P-096 race. The conversations' worktrees no longer run hooks, not even the user's legitimate ones. Network git stays open (P-090); filters are annulled except git-lfs (P-089).

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:184-187` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0044 (the verdict, the status it becomes and the condition that comes with it).
