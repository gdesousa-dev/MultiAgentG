# ADR-0045 · Conversation worktrees under the state folder

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise.

## Decision

The conversations' worktrees (`worktree: true`) go to `<estado>/agente/worktrees` and not to `/tmp/conversation-worktrees`.

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line.

## Alternatives discarded

`/tmp/conversation-worktrees`; the source gives no reason.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:188-189` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
