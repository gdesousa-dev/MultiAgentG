# ADR-0043 · Read rules match relative paths and directory contents

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0043). The source says these decisions were covered by tests and changed in one line.

## Decision

`read` rules now also match the path relative to the `cwd` and what falls inside a directory (`rm -r prod` is governed by `edit prod/*`); a later exact `allow` saves that path.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: absolute paths, paths relative to cwd, content inside directories, `.` and `..` normalization, Windows and Linux separators, case when the filesystem requires it, symlinks and possible escapes; a later exact rule may grant a limited, clearly defined exception. If `read` is wanted as before, the parameter has to be split per tool.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:180-183` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0043 (the verdict, the status it becomes and the condition that comes with it).
