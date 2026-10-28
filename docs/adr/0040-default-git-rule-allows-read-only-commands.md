# ADR-0040 · The default git rule waives read-only commands only

- **Status:** proposed
- **Date:** 2026-09-30 (first recorded) · **Decides:** owner, pending: taken by the agents, awaiting the owner's validation

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it. The source says these decisions are covered by tests, change in one line, and are the ones in effect until the owner says otherwise. Fourth batch of the session.

## Decision

The default git rule is no longer `git *`: it only waives the read-only commands (`status`, `log`, `diff`, `show`, `branch` without creating…). `git add`, `commit`, `push`, `pull`, `fetch`, `checkout`, `merge`, `git -C dir …` and `git branch <new>` ask for confirmation in `preguntar` and `automatico`; a user's `allow` waives them, except the forms that run code or destroy (`config`, `-c`, `alias`, `rebase --exec`, `submodule foreach`, `reset --hard`, `clean`, `push --force`).

## Consequences

It is the one in effect until the owner says otherwise; it is covered by tests and changes in one line.

## Alternatives discarded

None discarded. The alternative the agent proposes for the owner: a second default level for `git add`, `commit`, `checkout`, `switch` and `fetch` (without `push` or `pull`).

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:160-168` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
