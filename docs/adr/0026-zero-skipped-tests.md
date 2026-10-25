# ADR-0026 · Zero skipped tests

- **Status:** in force
- **Date:** 2026-09-30 · **Decides:** owner

## Context

One of the owner's decisions of the cloud session of 2026-09-30. The owner: «corrige eso hasta que no haya test saltados».

## Decision

Tests: 0 skipped. A skip for a platform or for a missing tool is solved by writing the test for both platforms or by bringing the tool into the environment, never by disabling it.

## Consequences

Not recorded.

## Alternatives discarded

Disabling the test: excluded by the decision itself.

## Sources

- `MEMORIA.md:71` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:85-88` at the base commit `4247b06d`.
