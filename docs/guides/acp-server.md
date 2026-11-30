# The ACP server: an editor drives a session through the gate

`mag acp` makes the product the **agent** of the Agent Client Protocol (ACP).
An editor that understands ACP spawns this process, speaks JSON-RPC over its
stdio, and drives a conversation of the product —the same one the canvas, the
TUI and `/v1` see. The other direction, the product acting as the ACP *client*
of an editor's bridge, is `acp_permitidos`
(`infrastructure/agent_server/acp_permitidos.py`); this guide is the opposite
side of the same protocol.

There is no listening socket. The transport is this process's stdin and stdout.
Nothing is exposed to the network, and no credential travels over it.

## Using it from an editor

Point the editor at the command and let it spawn it when a session opens:

```jsonc
// Zed, settings.json (one agent entry per workspace to drive)
{
  "agent_servers": {
    "MultiAgentG": {
      "command": "mag",
      "args": ["acp", "--repo", "/path/to/your/repo"]
    }
  }
}
```

```jsonc
// VS Code, .vscode/mcp.json style entry for an ACP-capable extension
{
  "multiagentg": {
    "command": "mag",
    "args": ["acp", "--repo", "${workspaceFolder}"]
  }
}
```

The options carry what `mag run` carries, and mean what they mean there:

| Option | What it does |
|---|---|
| `--repo` | The working directory of the sessions this process creates. |
| `--state-dir` | The state directory: `brains.toml`, `permisos.toml`, `prefs.toml`. |
| `--agent` | An agent declared in `agents.toml` (P-125): its brain, its mode, its rules and its tools. |
| `--permission` | The permission mode of the sessions. The stored one by default, `preguntar` included. |
| `--timeout` | Ceiling of one driven turn, in seconds. |

## What the editor can and cannot do

The session is the product's conversation: the session id a `session/new`
answers IS the conversation id, so opening it in the canvas afterwards continues
exactly where the editor left it. An editor that reconnects with `session/load`
resumes that same conversation, and its history is replayed as its own stream.

What is deliberately NOT the editor's to set:

- **The model.** It comes from the brain (`brains.toml`) of the state directory,
  not from the ACP request. `session/set_model` is refused with its reason.
- **The mode.** The permission mode is what the execution gate reads on every
  decision; an editor that could set it could widen the gate from outside the
  product. `session/set_mode` is refused with its reason.
- **Credentials.** There is no `authenticate` for an editor to use: the brain's
  key is read from the product's environment, and an ACP request carries none.

## What runs, and who decides it

Every command goes through the execution gate, and only through it:

- **The tools inside the conversation** (`terminal`, `file_editor`,
  `task_tracker`) are decided by `gate_ejecucion`, exactly as in a conversation
  the canvas starts: a `deny` rule of `permisos.toml` denies it with its reason,
  and the denial is streamed to the editor as a failed tool call carrying that
  reason instead of being executed.
- **The stdio MCP servers a session declares** are authorized by
  `gate_superficies.autorizar_servidores_mcp` before the conversation is even
  created, so a deny rule denies the session with the gate's own reason and the
  command never runs.
- **The messages** the editor sends go through `gate_mensajes`, the same gate
  every other message of the product passes.

**What the gate would ask about does not run.** The conversation parks in
`waiting_for_confirmation`, which is the product's own ask: the canvas and the
TUI paint it with their buttons, and the bash route leaves the same kind of
confirmation in the single tray (`GET /api/confirmaciones`). The editor is told
the turn ended waiting —the parked turn comes back `refusal` and its `_meta`
names the conversation and whether it timed out. The ACP layer does not invent
a second approval channel, because a second channel would be a bypass.

## Credentials

A credential never travels over stdio, in either direction:

- the brain's key is read from the state directory's environment
  (`api_key_env` of `brains.toml`), and the ACP frames carry no key;
- a variable an editor declares for its MCP server is a **name**: the value is
  answered from the product's own environment, so a credential typed into the
  editor's request is dropped instead of forwarded. A name the product does not
  have is simply not set, and the server that needs it fails with its own error.

## Two loops, one seam

The ACP protocol is served on this process's asyncio loop; the app the product
mounts is driven with starlette's TestClient, which is a blocking portal with
its own. They cannot share a thread —the vendored conversation service writes to
subprocesses and to disks expecting to be driven the way `mag run` and the canvas
drive it. So the app's client is owned by one plain thread for the whole life of
the process, and every call of the app is handed to that thread and awaited from
the protocol's loop, which stays free for the editor's requests and the stream's
updates. There is no second app and no second conversation store.

## Reading the logs

The ACP frames are the only thing this process writes to stdout. Everything else
—the vendored server's own logging, the refusals of the gate— goes to stderr,
which is where an editor shows it. A refusal of the gate says which rule or mode
decided it, and the confirmation id when there is one.