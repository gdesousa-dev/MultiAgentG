# Shell tool parameters · `work_dir`, `timeout_ms`, `background`, `output_file`

The shell tool of the agent —the terminal the vendored agent server builds for
each conversation— accepts four parameters besides the command. They exist so
that what the owner reads in a log and what the agent asks for is the same
thing: a directory, a timeout in the unit a user writes, a command that does not
hold the turn, and a file with the whole output (B-27).

## The four parameters

| Parameter | What it does | What it does NOT do |
|---|---|---|
| `work_dir` | Runs the command in that directory (absolute, or relative to the conversation's working directory). | It does not widen what may run: the gate decides the directory as it decides any other path. |
| `timeout_ms` | The maximum time of the command, in milliseconds (`1` to `3600000`). The vendored timeout is in seconds, so this one is for a cut that would otherwise round away. | It does not change what runs: only how long it may run. |
| `background` | The command does not hold the turn; when it ends, a message in the conversation says so, with its exit code and the file its output went to. | It does not change what runs, so it does not change the decision either. |
| `output_file` | Name of the file the complete output goes to, inside the directory the terminal already writes its full output to. | It is a single name: no separators and no traversal, because a path nobody asked for is a path nobody decided. |

## Where they are decided

Everything the agent may run goes through the execution gate
(`infrastructure/agent_server/gate_ejecucion.py`), and these four do not go
around it:

- **`work_dir`** is decided by `application/command_gate.decidir_shell`, which
  is the same decision as any other command plus one more: the directory itself,
  judged with the `read` rules and the protected paths that already govern every
  path outside the working directory (`read *.env deny`, the state's `.env`,
  `/proc/*/environ`…). The strictest of the two decisions wins. A directory
  outside the working directory follows exactly the same rule as a file outside
  it: with the default rules it is allowed, and a `read` rule in deny names it
  and refuses it.
- **A relative path inside the command is compared from `work_dir`**, because
  what `cat secreto.txt` reads depends on where it runs. The same command can be
  allowed in one directory and refused in another, and that is the gate, not the
  parameter.
- **`background`** changes nothing of the decision: the same command is judged
  once, by the same rules, before it starts.
- A directory that only settles when the shell expands it (`$DIR`, `proy*`) is
  refused: the gate would be deciding a path it does not see.

The gate is applied in front of the executor, and a command it refuses never
starts: the tool answers with an error observation that carries the reason, the
same shape the vendored session uses for its own refusals.

A command that does not hold the turn is judged once, by the same rules, and
then runs on the vendored bash route —which carries its own execution gate, the
one the route already had— with the directory it was given. There is no second
shell behind it.

## What runs and where it is written

Nothing here is a second shell: the four parameters ride on the tool the agent
already has, and the running is done by the vendored terminal session for a
command that holds the turn and by the vendored bash route for one that does
not. The whole output lands in the same directory the terminal already writes
its full output to (`observations/` beside the conversation), with a 5 MiB cap
and the head and the tail kept. A registered secret never lands in it: the text
is masked with the conversation's own secret registry, and without one to mask
with the file is simply not written.

## One thing that is not the same everywhere

The terminal of the agent is one persistent session, so a directory only lasts
as long as the command that asked for it: on a POSIX shell the command runs in a
subshell and the session stays where it was; on the PowerShell of Windows the
session's location moves to the working directory and stays there, because a
`Push-Location`/`Pop-Location` around the command would report the exit code of
the pop instead of the one of the command. The observation says which directory
the session ended in, so the agent can see it either way.

- `docs/architecture/reports/2026-11-12-parity-audit-deep.md` (item B-27, the
  acceptance criteria this implements).
- `docs/architecture/layers.md`, `infrastructure/agent_server/`, for where the
  mounting hooks the vendored tools.
- `tests/multiagentg/test_shell_params.py`, which runs each parameter against a
  real shell.