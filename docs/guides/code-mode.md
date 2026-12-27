# Code Mode: the `execute` tool

Code Mode runs the JavaScript the model writes and calls the agent's own tools
from inside it (B-24, the G-1 and G-2 rows of the deep parity audit). It exists
for what a turn per tool is bad at: several independent reads at once, and a
result that is filtered before it reaches the model.

```text
Read package.json and README.md in parallel, then return their setup details.
```

## What a script can reach

The runtime is the Node.js on the machine, run as a child process in a folder of
its own under the state directory (`<state>/codemode-runs/<pid>-<uuid>`), which
is created for the run and deleted when it ends. What the script sees is in its
scope and nowhere else:

- **`tools`** — one async function per tool the CONVERSATION's agent has. The
  catalog is the agent's own list, not the whole registry: a tool the model was
  not given is not given to the script either, and `execute` itself is not in it
  (a script that could call `execute` could nest without end). MCP tools the
  conversation opened are in the catalog, because they are in the agent's list.
  `await tools.glob({pattern: "**/*.py"})` is the same tool, the same executor
  and the same observation the agent would get by calling `glob` directly.
- **`session`** — `rename` and `move`, the two session operations of G-2 (see
  below).
- **`fetch`** — one URL, answered with the page as text. It is the product's own
  page reader, the one the agent's `webfetch` tool uses: the same destination
  rules (no local address, no cloud metadata, no redirect followed), the same
  size cap and the same "no credential of the user is sent".

**What the runtime does not have**, by mechanism and not by trust: no
filesystem, no module import and no timers. `require`, `process`, `module`,
`setTimeout`, `setInterval`, `queueMicrotask` and Node's own `fetch` are removed
from the global object before the script runs, and a resolution hook installed
with `--import` refuses EVERY module import, built-ins included —`await
import("node:fs")` does not resolve. `console.log` goes to stderr and comes back
in the answer.

The script is compiled with `new Function` in strict mode: it sees globals only,
so the harness's own variables are not reachable from it either.

## What the gate decides

Code Mode is not a bypass; it is one more action of the agent.

**The action itself.** `execute` runs code, so it is not a read: the execution
gate the product installs on `Agent._requires_user_confirmation`
(`gate_ejecucion`) decides it like any other action. Its identity is
`("execute", "*")` —a script has no single operand—, so a rule of
`permisos.toml` removes Code Mode from a profile the same way the reference
product documents it:

```toml
[[reglas]]
herramienta = "execute"
patron = "*"
veredicto = "deny"
```

**What the script calls.** Every catalog call and every `fetch` is decided by
the one decision function the agent's actions go through (`decidir_accion`),
before it runs: a command of the terminal is decided as a command, with the
classifier of the bash route, and the rest with their own names, paths and
annotations. A denial is an error the script can catch. What would need a
CONFIRMATION is refused with its reason, because a tool that runs inside an
action cannot open the second confirmation nobody would answer —and an
unattended automation run gets the reason it already has
(`politica_de_corridas`). That is where Code Mode could become the bypass
everything else forbids, so it does not become it.

## The caps

Read from `prefs.toml`, state layer first and a project's `.mag/` layer over it
(P-120), which only lowers the caps and raises the price
([managed-config.md](managed-config.md#a-project-only-adds-limits)):

```toml
[code_mode]
max_code_bytes = 64000        # the largest script one call accepts
timeout_s = 60                # how long a run may take before it is killed
cost_per_execution = 0.0      # what ONE executed script costs; absent, no price
```

`cost_per_execution` is declared, never inferred: with no value a run is counted
without money and the answer says so, the same way a brain profile that declares
no price counts its tokens and says so.

## The accounting

One executed script is one line in the ONE accounting (`/v1`'s), under the name
`execute`, with the declared price or with none. A run that is refused, over the
cap or without a runtime on PATH is not counted: what never ran is not in the
accounting. The answer says whether the run was counted.

## The session namespace

- `session.rename({title, sessionID?})` changes the title of a conversation: the
  one the script runs in by default, or the one `sessionID` names. The title is
  written on the vendored conversation service, the same record the interface's
  `PATCH /api/conversations/{id}` writes.
- `session.move({sessionID, directory})` moves the live session to another
  conversation, with `directory` as its workspace, through the live session
  record (`sesion_viva`, P-118): what moves is where the app IS. The
  conversations themselves stay in the server's store, which is the only store
  this product has for them, and the directory has to exist on this machine.

Both operations are decided by the gate like the rest, with their own names
(`session_rename` and `session_move` as tools a rule can name).

## Where each piece lives

| Piece | File |
|---|---|
| The tool: name, schema, registration | `infrastructure/agent_server/codemode_tool.py` |
| The run, the catalog, the protocol, the accounting | `infrastructure/agent_server/codemode_body.py` |
| The caps as pure data | `domain/codemode.py` |
| The `execute` identity in the gate | `gate_ejecucion._recurso_de_ejecuta` |
| The mount: registration and the three handles | `agent_server.create_app` |

## What is deliberately not here

- **A shell.** `execute` runs JavaScript; a shell is the `terminal` tool, with
  its own parameters (B-27).
- **A second permission mechanism.** Every decision is the gate's, for the
  action and for each call.
- **Timers in the script.** A deadline is enforced by the host, which kills the
  process.
- **Node installed by the product.** Without Node on PATH the answer says there
  is no JavaScript runtime; nothing is downloaded at run time.