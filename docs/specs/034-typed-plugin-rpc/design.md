# Design · Spec 034 · Typed plugin RPC

- **Patterns:** none; the implementation adds a parent-owned RPC registry/router between the authenticated HTTP surfaces and trusted plugin generations.

## The problem

RPC contracts contain executable validators and handlers, so they cannot be reduced to a static OpenAPI fragment. Calls must use the official client envelopes and location semantics, while parent authentication, workspace validation, generation ownership and secret redaction remain stronger than plugin code.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| RPC registry | `infrastructure/plugins/rpc_registry.py` | `(location,id)` ownership, name rules, JSON Schema validation, active generations, method routing, limits, disposal/replacement and cancellation. |
| HTTP adapter | `infrastructure/plugins/rpc_route.py` | Exact official call route, location query and tagged error envelopes. |
| Child domain | spec-031 `js-host/` | `ctx.rpc.register`, callable `ctx.rpc(definition)`, Standard Schema validators, handlers, declared errors, size checks before writing and event emission. |
| Event adapter | `infrastructure/plugins/event_route.py` (new) | `GET /api/event`, live `rpc.*` envelopes, `types` filter, queue bounds and unload cleanup. |
| Mount | `infrastructure/agent_server/agent_server.py` | Register both routes in `_registrar_rutas_propias` among the routes that authenticate before the body, and pass `_check_bearer_or_401` in: the plugin package never imports the agent server back (layer rule R5). |
| Client fixtures | `tests/multiagentg/fixtures/js-plugins/rpc/`, `test_plugin_rpc.py`, `test_plugin_rpc_events.py` | Real official-client calls, both schema kinds, events, locations and lifecycle. |
| Guide/release | `docs/guides/plugins.md`, version/lock/audit sources | Contract/error/location/limit documentation and synchronized release. |

The parent registry keys a definition by canonical location and RPC id. A registration records owner plugin, runtime generation, method names and child callback handles. Calls never create a listener: HTTP and cross-plugin requests enter the same parent router and are forwarded over the owner's existing private runtime pipe. Plugin-side calls carry only `{signal}`.

The external route exactly matches the generated client: POST `/api/rpc/{rpcID}/{method}`, at most one `location[directory]` query parameter and body `{input}`. Authentication runs before body/schema work. The only valid location is the live workspace of `SesionViva.espacio()`, and the generation must have been started with it; anything else is one same `rpc.unavailable`. No path is discovered or accepted merely because it exists.

Validation is split by kind. Standard Schema validators are code and run in the child, before and after the handler, and their transformed results are what travels. JSON Schemas are data and are validated in the parent with `jsonschema` (Draft 2020-12, empty reference registry), before forwarding the input and after receiving output or error data. The registered definition decides.

Declared errors carry their validated type/message/data. External responses use 400 `_tag:"RpcError"` for invalid input/declared method errors, 404 with that tag for unavailable/method-not-found, and 500 `_tag:"RpcInternalError"` for internal/invalid-output, preserving `rpc.*` type and optional data. A body that is not an object is 400, never 422. Internal exception details stay in bounded redacted diagnostics rather than arbitrary response data.

Limits are those of R6: input and output frames within 1 MiB, error data and event data 65,536 bytes, error message 4,096 bytes, 256 events per subscriber. The sender checks before writing, so an oversized payload fails its call and never the plugin. Payloads are never rewritten; a session or approval token inside one refuses the operation.

An AbortSignal/client disconnect cancels the child invocation and marks its request id closed. Late frames cannot complete it. Reload uses the spec-031 candidate protocol: a quiesced or preparing generation answers `rpc.unavailable` without queuing; candidate registrations/events remain private until activation; a failed candidate is disposed and the old registration is callable again.

`events.emit` publishes on the live stream that `GET /api/event` serves, with `type="rpc.<id>.<event>"`, a unique server id, `created` in Unix milliseconds, `location` `{directory}` and validated object data. There is no durable replay and no `server.connected` event. Client `subscribe` filters the stream by full type; `on` wraps it, handles one event at a time and ends the subscription if the handler throws. Unloading a plugin closes the subscriptions it opened; other subscribers and `/api/event` streams stay open. Later emits from a disposed registration are rejected without touching a new owner's registration. If spec 031 has merged a server-wide event source, the route reads from it.

Compatibility tests import the same portable definition into `@opencode/client` 2.4.5 and the server fixture, then exercise method outputs, expected errors and live events on the real loopback app. No provider or external network is involved.

## Design decisions

- One parent router for HTTP and cross-plugin calls prevents divergent validation/location behavior.
- The official tagged envelopes and route are compatibility requirements, not implementation details to rename.
- RPC events are ephemeral public events, not conversation history or another persistence channel.
- Trusted runtime generations own handlers; parent services own auth, location, transport and redaction.
