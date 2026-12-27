# ADR-0087 · The default tool set of the agent

- **Status:** in force
- **Date:** 2026-12-27 · **Decides:** owner

## Context

A normal conversation got three tools (`terminal`, `file_editor`, `task_tracker`) although the
product had more built (spec 043).

## Decision

One set serves the Canvas, `mag tui`, `mag run` and `mag acp`: the three, `glob`, `grep`,
`websearch`, `pregunta` and `execute`. Each of the last three is offered only where it can work:
`websearch` with a configured provider, `pregunta` where somebody can answer, `execute` with Node.
The server completes a request that carries the three base tools, so no client keeps a list of its
own. The entry that chose its set says so in the `magtools` tag, which can only narrow.

`webfetch` stays out of the set until the owner decides whether it may run unasked in `automatico`.

Subagents keep what they had, and the execution gate rules every call as before.

## Consequences

- A request for the three base tools gets the whole set; to narrow it, the agent declares `tools`
  or the entry passes `--tools`.
- A resumed conversation keeps the tools it was created with.
- An install with no search key sends no query anywhere.
