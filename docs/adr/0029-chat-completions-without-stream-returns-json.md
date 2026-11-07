# ADR-0029 · Chat completions without stream returns JSON

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0029). The source says these decisions were covered by tests and changed in one line.

## Decision

`/v1/chat/completions` without `stream` answers JSON (like the OpenAI API).

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: the P-066 extension preserves content, `tools`, `tool_calls`, `tool_choice`, `finish_reason`, `tool`-role messages, usage and admitted metadata; an unsupported parameter is an explicit error or documented as unsupported, never silently dropped.

## Alternatives discarded

Not recorded.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:135` at the base commit `4247b06d`.
- First recorded in commit `c983429d` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0029 (the verdict, the status it becomes and the condition that comes with it).
