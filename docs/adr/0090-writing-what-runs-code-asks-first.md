# ADR-0090: writing what runs code or instructs the agent asks first

Status: accepted (2026-12-28)

## Context

In `automatico` a project write runs unasked (spec 043). Some project files run code by
themselves (git hooks and config, editor tasks, CI workflows) or change what the agent obeys
(`.mcp.json`, `.mag/`, agent, plugin and hook definitions).

## Decision

Writing one of them asks first, with the same once / always / deny answers as a secret file:
refused where nobody can answer, unchanged in `bypass`, and no wider for a subagent. The list is
data in `domain/secret_files.py`; it applies inside the project only (outside already asks).
"Always" covers one path. A terminal command that names one asks, even to read it: the match
is a safety net, not a sandbox.
Links are followed before the `..` after them; the question and the stored grant name what the
link leads to, for secret files and outside writes too. A command that makes a link to a protected
file or to a folder that holds one asks.
Terminal matching is a safety net, not a sandbox: a command can build a path the text does not show.
