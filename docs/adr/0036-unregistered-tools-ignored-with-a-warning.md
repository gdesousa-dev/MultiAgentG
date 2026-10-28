# ADR-0036 · Tools the server does not register are ignored with a warning

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise.

## Decision

A tool that the server does not register is ignored with a warning in the log (not 422), so as not to break profiles saved with the browser.

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line.

## Alternatives discarded

Answering 422, which would break profiles saved with the browser.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:150-151` at the base commit `4247b06d`.
- First recorded in commit `3fa5a140` (2026-09-30): evidence of the date.
