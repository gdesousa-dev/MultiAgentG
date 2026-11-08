# ADR-0040 · The default git rule waives read-only commands only

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

Taken by the agents so they could wire the feature, while the owner had not decided it; the owner accepted it on 2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0040). The source says these decisions were covered by tests and changed in one line. Fourth batch of the session.

## Decision

The default git rule is no longer `git *`: it only waives the read-only commands (`status`, `log`, `diff`, `show`, `branch` without creating…). `git add`, `commit`, `push`, `pull`, `fetch`, `checkout`, `merge`, `git -C dir …` and `git branch <new>` ask for confirmation in `preguntar` and `automatico`; a user's `allow` waives them, except the forms that run code or destroy (`config`, `-c`, `alias`, `rebase --exec`, `submodule foreach`, `reset --hard`, `clean`, `push --force`).

## Consequences

It is covered by tests and changes in one line. The acceptance of 2026-11-07 carries a condition: only real reads are exempt (`status`, `log`, `diff`, `show`, branch queries that create/modify no ref); never considered safe by default: `config`, `-c`, `alias`, `rebase --exec`, `submodule foreach`, `reset --hard`, `clean`, `push --force`, hooks, filters, helpers and external commands.

## Alternatives discarded

None discarded. The alternative the agent proposes for the owner: a second default level for `git add`, `commit`, `checkout`, `switch` and `fetch` (without `push` or `pull`).

## Sources

- `MEMORIA.md:124-127` at the base commit `4247b06d` (section heading and its note).
- `MEMORIA.md:160-168` at the base commit `4247b06d`.
- First recorded in commit `15407f90` (2026-09-30): evidence of the date.
- Owner's decision of 2026-11-07: `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0040 (the verdict, the status it becomes and the condition that comes with it).
