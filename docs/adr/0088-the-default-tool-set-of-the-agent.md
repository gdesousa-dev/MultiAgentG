# ADR-0088 · The default tool set of the agent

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

What a project brings is not the user's word (owner, 2026-12-28): its hooks, its skill commands, its
MCP server commands and their tools ask once, always or no, and only the user's settings keep an
always. The user's own run unasked. A Code Mode script is unsandboxed code and asks every time. The
secret and outside checks follow the terminal's directory after a `cd`.

Subagents keep what they had, and every call still passes the execution gate.

## Consequences

- A request for the three base tools gets the whole set; to narrow it, the agent declares `tools`
  or the entry passes `--tools`.
- A resumed conversation keeps the tools it was created with.
- An install with no search key sends no query anywhere.
- In `automatico`, what nobody evaluated runs: the model's commands and the tools and commands of
  the user's own hooks, skills and MCP servers. What cannot be traced to the user's own asks.
- In `automatico`, paths outside the project are read unasked and pages are fetched unasked. Secrets
  are recognised by file name: it is a safety net, not a sandbox.
- A subagent asks in the tray for that action alone, with no always (ADR-0087); an always the user
  already gave holds for it, and where nobody can answer it is refused.
- The built-in `ask` on env files of spec 027 confirms in `preguntar` and `automatico`.
