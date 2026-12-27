# ADR-0087 · The default tool set of the agent

- **Status:** in force
- **Date:** 2026-12-27 · **Decides:** owner

## Context

A normal conversation got three tools (`terminal`, `file_editor`, `task_tracker`) although the
product had more built (spec 043).

## Decision

One set serves the Canvas, `mag tui`, `mag run` and `mag acp`: the three, `glob`, `grep`,
`webfetch`, `websearch`, `pregunta` and `execute`. Each of the last three is offered only where it can work:
`websearch` with a configured provider, `pregunta` where somebody can answer, `execute` with Node.
The server completes a request that carries the three base tools, so no client keeps a list of its
own. The entry that chose its set says so in the `magtools` tag, which can only narrow.

In `automatico` mag asks about nothing except dangerous commands (owner, 2026-12-27): a default tool
asks only for an `ask` rule the user or a project wrote and for the `pre_tool` hook; a command asks
only when its risk is high. An unknown risk asks for nothing: the classifier gives it to nearly every
command. A fixed list of dangerous commands (`domain/commands/dangerous.py`)
is high risk whatever a rule allows. Denials do not change. It is a safety net, not a sandbox.

Two things still ask in `automatico` (owner, 2026-12-28): reading or changing a secret file and writing
outside the project. The user answers once, always or no; always is one file or one folder, kept in
the user's state, listed and revocable in the tray. A dangerous command is asked every time.

Subagents keep what they had, and every call still passes the execution gate.

## Consequences

- A request for the three base tools gets the whole set; to narrow it, the agent declares `tools`
  or the entry passes `--tools`.
- A resumed conversation keeps the tools it was created with.
- An install with no search key sends no query anywhere.
- In `automatico`, what nobody evaluated runs: commands, MCP tools, and the commands of hooks,
  skills and MCP servers, those a project declares included.
- In `automatico`, paths outside the project are read unasked, pages are fetched unasked and Code Mode
  scripts run unasked. Secrets are recognised by file name: it is a safety net, not a sandbox.
- The built-in `ask` on env files of spec 027 confirms in `preguntar` and `automatico`.
