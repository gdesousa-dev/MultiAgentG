# MCP depth: what a server declares and who decides

An MCP server was opened, its tools were listed and its deadline was the one
global number the conversation happened to pass. Everything a server declares
about itself —its own deadline, the transport its address implies, the
instructions it hands over at the handshake, the resources it holds, the data it
wants to ask the user for— went unread. This is what is read now, and what
decides after it is.

Two rules hold everywhere below:

- **One adapter.** Every opening goes through the vendored tree's one factory,
  `create_mcp_tools` (`vendor/openhands/sdk/mcp/utils.py`), and every server
  still goes through the surfaces gate (`autorizar_servidores_mcp`,
  `infrastructure/agent_server/gate_superficies.py:121-134`). There is no second
  MCP client, no second protocol and no second normalization of a server; the
  depth is read through the client the SDK already builds, and it is installed
  by substituting three vendor module attributes at runtime, idempotently,
  without editing `vendor/`.
- **A refusal names its reason, and nothing is invented.** A server that cannot
  be opened is left out with its reason and the rest of the group is kept; a
  form the tray cannot offer is declined; a resource that carries a credential
  is left out (`domain.secretos.hallazgos`, the rule the memories already obey).

## The deadline of each server is its own

A server declares its deadline in the settings store, and the unit is the one
the canonical MCP configuration uses:

```toml
# The vendored settings store, one entry per server. `timeout` is MILLISECONDS
# (`fastmcp.mcp_config`: "Maximum response time in milliseconds") and
# `sse_read_timeout` is SECONDS, which is what the transports take. A server
# that declares neither one takes the caller's deadline, which is the product's
# one global default (30 s, `_RUNTIME_MCP_TIMEOUT_SECS`).
[servidores."mi-servidor"]
url = "https://ejemplo.test/mcp"
timeout = 5000
```

What is read (`domain.mcp_profundidad.plazo_de`):

- both fields are read and the one that **cuts first** wins: the most demanding
  deadline is the smallest one, and that is the one that protects the turn;
- a declaration is a number a person wrote, so it is bounded: below 50 ms a
  connection cannot answer at all, and above 600 s a turn would hang, so a
  declaration outside those bounds resolves to the bound;
- a value that is not a number (`"30"`, `true`) is not a deadline: the server
  takes the caller's.

Every server is opened on its own, with its own deadline, so a slow server
cannot hold the turn of a fast one. A server that cannot be opened —its deadline
too short for it— is left out with its reason and the other servers of the
group keep their tools, which is what a single config for all of them did not
do: the composite transport of the vendored tree skips a dead server silently
and the whole conversation's listing loses it without a word.

## The transport is negotiated, not fixed

A server with an address and no transport declared is left without one, which
is what the vendored model accepts (`MCPServer.transport` is optional) and what
the adapter reads the address to resolve: streamable HTTP or SSE. Writing
`auto` resolves to no transport here, and the address decides. A server with a
command is local whatever was written: a command is not an address.

The protocol version is negotiated the same way: the client offers what it
supports and the handshake answers with a version both sides understand, so a
server on an older version keeps working.

## One connection per server, kept while its tools are used

The openings are grouped (`GrupoMcp`): the tools of a server, its resources and
its instructions all go through the ONE client that server's own deadline
opened. The group is what the vendored conversation asks the provider for, and a
connection lives as long as the tools that carry its face: the conversation
closes them through the tools, the same lifetime the vendored tree implements
(`LocalConversation._close_runtime_tools` closes each tool's executor, and a
shared connection is closed by the first of them, idempotently).

There is deliberately no finalizer on the group: the conversation asks for the
tools and drops the group on the spot, and a finalizer that closed there would
close the connections while the tools the agent is about to call are the ones
that carry them —the vendored executor answers "the client has been closed and
cannot be reconnected" to every later call.

## The name of a tool is its server's, always

The adapter namespaces a tool only when its transport mounts several servers
(`fastmcp/client/transports/config.py`), so the same tool was called `alpha`
with one server configured and `uno_alpha` with two, and every rule naming it
followed that drift. Each tool is named `<server>_<tool>` here, always
(`domain.mcp_profundidad.nombre_de_herramienta`): the model sees one name per
tool whichever number of servers is configured.

The permission identity stays `mcp:<server>:<tool>` (P-042), because the tools
carry their connection's face, and the face answers the gate with the servers
of the GROUP: with more than one server the gate trims the prefix
(`domain/risk/mcp.servidor_y_herramienta`) and the identity is the documented
one. With exactly ONE server configured the gate's own reader does not trim —
its single-server branch exists for the adapter's unprefixed listing, and it is
pinned by `tests/multiagentg/test_mcp_identidad.py`— so the identity of a tool
of a single-server conversation reads `mcp:<server>:<server>_<tool>`, the server
named twice. A rule can name it either way; what is stable in both cases is the
NAME the model calls.

## The resources of a server have their own action

A resource is a thing the server holds and the model reads, not a tool the
server runs, so it gets its own name (`<server>_resource_<name>`) and its own
identity: a rule of `permisos.toml` can name one resource without naming the
tools of its server.

```toml
[[reglas]]
herramienta = "mcp:mi-servidor:resource_docs-readme"
patron     = "*"
veredicto  = "deny"
```

The `<name>` comes from the resource's address and not from the server's label
for it —two resources may share a label— and the whole address is kept: two
addresses pointing at things called the same in two places are two names, not
one. A resource is read from the server every time it is asked for; nothing is
cached here.

## The elicitation of a server is asked in the tray

A server may ask the user for data in the middle of a call. The request arrives
on the client's own event loop, so the wait for the answer leaves that loop
(`anyio.to_thread.run_sync`) and the question is asked in the ONE tray of
pending confirmations (`gate_ejecucion.Confirmaciones`, P-044), the same one a
bash command, an MCP server, a hook and the question tool use:

- a form whose fields are choices —an `enum`, or a boolean— is asked field by
  field, with the options the server declared, and the answers go back as the
  object the schema describes;
- a form with a field the tray cannot offer —free text, an unbounded number— is
  declined with the field named: the tray answers with an option that belongs to
  the question and nothing else;
- a form with no fields, and a URL the server wants opened, are declined;
- an unanswered form expires at the tray's own deadline, and the question is
  left rejected there: a decline IS an answer, and the server decides what to
  do with it. What never happens is an invented value.

## What every request says about the session

Every tool call and every resource read travels with the session it belongs to
in the request's `_meta`:

```json
{"multiagentg": {"product": "multiagentg", "server": "mi-servidor",
                 "session": "el-id-de-la-conexion"}}
```

That is the whole content: no credential, no path, nothing of the workspace.
A server that logs or audits sees which session of which product is talking to
it, and nothing else. The identity of the handshake says the product and its
version, and not the adapter's default.

## The instructions of a server go where the prompt already has its suffix

The handshake of a server may carry instructions for the model. They are read
from the connection that got them and appended to `system_message_suffix`, the
place the vendored agent already publishes for a suffix of the system prompt: a
block per server, cut at 8 KiB so one server cannot displace the rest of the
prompt, and nothing at all for a server with nothing to say.

## Where it is installed

`create_app` calls `instalar_profundidad_mcp()` (`agent_server.py:1605-1616`),
after the execution gate: every opening it makes is a `create_mcp_tools` call,
and that factory is already wrapped. The three substitutions —the client class
the one factory builds, the settings-backed provider and the conversation's
runtime MCP tools— are marked and idempotent, so a second installation wraps
nothing twice.

## OAuth from the CLI

`mag mcp auth NAME` drives the OAuth exchange of an already configured remote
OAuth2 server through the running local server, and `mag mcp logout NAME`
clears what it acquired:

```powershell
# The server runs with the same state directory and OH_SECRET_KEY as this terminal.
$env:MAG_AUTH_TOKEN = "<the session token the server was launched with>"
mag mcp [--state-dir DIR] auth NAME [--url http://127.0.0.1:8082]
mag mcp [--state-dir DIR] logout NAME
```

- `NAME` is one server already in the manifest, remote and with
  `auth.strategy="oauth2"` (`mag mcp add ... --autorizacion oauth2`); anything
  else exits 1 before a route is called.
- The token is the session one, read from `MAG_AUTH_TOKEN` (never an
  argument); `--url` is loopback only, the same rule as `mag api`.
- `auth` starts one job on `POST /api/mcp/oauth/start` and prints the
  authorization URL once. The person opens it, authorizes, and pastes the
  callback URL back: on a terminal it is asked with `getpass` (never echoed);
  piped, it is one line of standard input. Blank input or EOF exits 1 before
  anything is sent.
- The job is then followed until it ends. The deadlines are finite and
  counted on the monotonic clock: 35 s per HTTP request, 5 s waiting for the
  callback to be ready (polled every 0.25 s) and 120 s for the job to end
  (polled every 1 s). A timeout exits 1 with nothing written.
- Only a `succeeded` job with `ok=true` and a valid `oauth_state` writes: it
  replaces the whole `auth.state` of that server in the encrypted settings
  store, keeping the server, its static `authentication` and the sibling
  settings. `logout` removes that whole `auth.state` and keeps everything
  else; a server without state exits 0 without rewriting the file.
- `mag mcp list` reports the persisted credential state, not live health:
  `oauth=not-required` (not OAuth), `oauth=pending` (OAuth, no state yet) or
  `oauth=succeeded` (OAuth with state). `pending`, `authorizing`, `succeeded`
  and `failed` are the running job's words, printed only by `auth`.
- Nothing secret is printed on any path: not the callback URL or its
  authorization code, not the tokens, the client secrets or `oauth_state`.
  Errors are fixed text selected from the operation, the HTTP status, the job
  status and `error_kind`. The authorization URL is the only URL printed.
- The server and the CLI must use the same state directory and the same
  `OH_SECRET_KEY`. An explicitly named `--state-dir` always wins over an
  inherited `OH_PERSISTENCE_DIR`, even when it is the default one; only an
  omitted flag honors the inherited value.

## What is not here yet

- **Declaring the deadline from `mag mcp add`.** The field is read and honoured
  (`domain.mcp_profundidad.plazo_de`), and the vendored model accepts it, but
  the write path does not carry it: `Peticion`
  (`infrastructure/mcp/configuracion.py:73-90`) has no deadline field and the
  `add` parser (`presentation/cli.py:531-577`) no flag for it. Until those
  surfaces declare it, a deadline is written into the settings store directly.
- **The instructions of a server whose tools are all denied** are still joined
  to the prompt: the omission the reference product documents is not
  implemented.
- **Listing the resources of a server as a tool** (`list_mcp_resources`) is not
  exposed: a resource is exposed as its own read tool, and discovery is what the
  server listed at open time.