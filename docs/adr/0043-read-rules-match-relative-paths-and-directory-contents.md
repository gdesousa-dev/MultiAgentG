# ADR-0043 · Read rules match relative paths and directory contents

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise.

## Decision

`read` rules now also match the path relative to the `cwd` and what falls inside a directory (`rm -r prod` is governed by `edit prod/*`); a later exact `allow` saves that path.

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line. If `read` is wanted as before, the parameter has to be split per tool.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:180-183` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
