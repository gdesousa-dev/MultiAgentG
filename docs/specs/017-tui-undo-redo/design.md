# Design · Spec 017 · TUI undo and redo commands

- **Patterns:** none; the implementation adds two client wrappers and two ordinary-mode input branches over existing history routes.

## The problem

The TUI's `on_input_submitted` has MCP-input and model-message paths. History routes already move record and worktree together and return `Resultado.respuesta()` with `sentido`, `paso`, `resguardo`, `aviso`, `punto` and `limite`. The UI must preserve MCP precedence, bind the operation to the submission-time conversation and consume only validated safe response fields.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Commands | `presentation/tui.py` | In ordinary message mode, recognize exact `/undo` and `/redo`, clear immediately, validate open conversation, capture its id and start the deferred worker/render outcome. |
| Client | `infrastructure/agent_server/tui_client.py` | Add `deshacer(conversation)` and `rehacer(conversation)` wrappers and exact success validation beside existing route methods. |
| Tests | `tests/multiagentg/test_tui_history.py`, `test_tui_cliente.py`, `test_tui_mcps.py` | Command/client/worker/error/MCP-precedence behavior; existing history suites supply backend regression coverage. |
| Release | Eight existing version-bearing files | Next free patch, synchronized versions and regenerated `uv.lock`. |

The existing `_linea_pedida` branch remains first and unchanged. Only when no MCP line is pending are exact `/undo` and `/redo` matches handled, before the model `_enviar` branch. Matching is case-sensitive after trimming: `/undo anything` is an ordinary model message. Empty input follows current behavior.

The recognized command clears the composer immediately. If no conversation is open, it renders `(sin conversación abierta: ctrl+n crea una)` with no route, worker, model send or refresh. Otherwise `on_input_submitted` captures `conversacion = self.abierta` and passes `partial(self._historial, sentido, conversacion)` to `run_worker(name="enviar", exclusive=True)`. Textual creates and awaits the coroutine. A later selection change cannot retarget an already-submitted operation.

A send, `/undo` or `/redo` written while `ctrl+n` is pending waits for that creation and acts on the new conversation, never on the one still on screen; sends and history take turns per conversation, so one never waits for another's.

The `enviar` group coordinates only `_enviar` and `_historial`; no mutual-exclusion claim is made about `crear`, `resolver`, `mcp` or `refresco`. `_historial` calls `self.cliente.deshacer(conversacion)` or `rehacer(conversacion)` and never `self.cliente.enviar`. Success renders only validated `sentido`, `paso.id`, `punto`, `resguardo` and `aviso`, then awaits `_refrescar()` for the conversation open at refresh time without reassigning `self.abierta`.

The client wrappers pass the captured id as JSON `conversation`, not a query parameter. Existing `_post` supplies both token headers, loopback refusal, `trust_env=False`, the finite timeout and HTTP/transport `ErrorTui` conversion. No route or backend source changes.

Each wrapper returns a response dictionary only after validating that `sentido` is the requested operation, `paso` is a dictionary containing string `id`, `punto` and `limite` are integers but not booleans, and `resguardo` and `aviso` are strings. Additional response fields and additional `paso` fields are ignored and never rendered. Empty 2xx content, invalid JSON, a non-dictionary response or any missing/wrong required field raises `ErrorTui(0, "invalid history response")`. Detail contains neither response body nor decoded field values. Only a validated response reaches `_historial` and may trigger refresh.

## Design decisions

- No open conversation is local guidance with an already-cleared composer, not a route error.
- A failed command leaves open id and local history untouched and performs no refresh; rejected response values are never shown.
- The backend determines pointer movement, invalidation and restoration. The TUI does not infer a staged or alternate model.
- Tests fake `ClienteTui` and the worker boundary; route tests continue to exercise the real backend.
