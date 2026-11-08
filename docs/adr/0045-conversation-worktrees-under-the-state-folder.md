# ADR-0045 · Conversation worktrees under the state folder

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0045). The source says these decisions were covered by tests and changed in one line.

## Decision

The conversations' worktrees (`worktree: true`) go to `<estado>/agente/worktrees` and not to `/tmp/conversation-worktrees`.

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: conversation worktrees under the state folder with unique id, restrictive permissions, conversation association, safe cleanup, recovery when it applies, collision protection and symlink control; a worktree with useful changes is not deleted automatically without an express policy.

## Alternatives discarded

`/tmp/conversation-worktrees`; the source gives no reason.

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:188-189` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0045 (the verdict, the status it becomes and the condition that comes with it).
