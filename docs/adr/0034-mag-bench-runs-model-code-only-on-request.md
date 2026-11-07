# ADR-0034 · mag bench runs the model's code only on request

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0034). The source says these decisions were covered by tests and changed in one line. Third batch of the session.

## Decision

`mag bench` runs the model's code only with `--ejecutar-codigo` (the orchestrator, per `AGENTS.md` §8); without the option, `instr-1` measures only the form.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: the generated code runs only with `--ejecutar-codigo`, kept as consent for a dangerous operation and not confused with the removed `--auth-token`; without the flag the bench measures shape only and says so; with the flag the execution uses the strong isolation of P-079.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:144-146` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0034 (the verdict, the status it becomes and the condition that comes with it).
