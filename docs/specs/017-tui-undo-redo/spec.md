# Spec 017 · TUI undo and redo commands

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-06 (ADR-0078 autonomous approval after applying every review-r1 finding)
- **Topic:** Expose the existing per-step undo/redo engine through the TUI with `/undo` and `/redo` instead of sending those lines to the model.
- **Ticket:** N-20 / row 24
- **Decisions:** Uses ADR-0002, ADR-0037 and ADR-0078. Creates no new snapshot or history policy.
- **Design:** `design.md` fixes MCP precedence, captured conversation identity, exact response validation, worker behavior and error rendering.
- **Depends on:** `fix/sesion-reinicio-pc` merged first so the current TUI, MCP input and history fixes are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-06 | TUI `/undo` and `/redo` exposure over the existing routes, with focused tests | `tasks-r1.md` | not opened |

## Why

In ordinary message mode with an open conversation, the TUI currently sends every non-empty input to the model; MCP lines and input with no open conversation follow local paths. The authenticated routes and per-step file/conversation restoration already exist and are tested. The remaining gap is command exposure, not a second snapshot engine.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | In ordinary message mode (`self._linea_pedida == ""`), with an open conversation, a trimmed input exactly equal to `/undo` or `/redo` runs that operation and is never sent as a model message. While the composer is taking an MCP line, the existing MCP branch handles every input, including `/undo` and `/redo`; those are not history commands. Empty input and every other ordinary-mode input retain existing behavior. | TUI tests prove both commands and ordinary text routing, whitespace around commands and non-interception while an MCP line is pending. |
| R2 | r1 | `ClienteTui` calls `POST /api/deshacer/deshacer` and `POST /api/deshacer/rehacer` with body `{"conversation": <captured open id>}`, both existing token headers, `trust_env=False` and the existing finite timeout. Each wrapper validates the R4 success contract and returns only the original response dictionary; no second server/history client is introduced. | Client tests assert exact method, path, body, headers, proxy behavior, response decoding and every malformed-success class. |
| R3 | r1 | A recognized command clears the composer immediately after matching, captures `conversacion = self.abierta` after the no-open check and passes it with the direction to the deferred worker. The exclusive `enviar` group coordinates only `_enviar` and `_historial`, not crear/resolver/mcp/refresco. Textual receives a coroutine partial, never an already-created coroutine. Success renders `sentido`, `paso.id`, `punto`, `resguardo` and `aviso`, then refreshes through the existing path without retargeting the operation or reassigning `self.abierta`. | Tests inspect cleared input, captured id even after a deferred selection change, `enviar` exclusivity/deferred creation, exact safe fields and refresh; no optimistic local history mutation or unrelated-worker race claim. |
| R4 | r1 | With no open conversation, the already-cleared command renders exactly `(sin conversación abierta: ctrl+n crea una)` with no route/worker/model/refresh. Success requires `sentido` equal to the requested operation, `paso` dict with string `id`, integer-but-not-bool `punto` and `limite`, and string `resguardo`/`aviso`; additional fields are ignored and never rendered. Empty 2xx, invalid JSON, non-dict and missing/wrong fields raise `ErrorTui(0, "invalid history response")`, with no response body/decoded values in detail. Every other `ErrorTui` and transport failure keeps the conversation open and does not refresh or alter local history. | Tests cover no-open cleared composer/guidance, 400/401/404/409/500, transport, empty/invalid/non-dict 2xx, every missing/wrong required field including limite/bool punto/wrong sentido, rejected-value redaction and no fabricated success. |
| R5 | r1 | Reuse backend pointer movement, redo invalidation, file restoration and safeguards; add no record, snapshot engine or local redo stack. Existing history/TUI suites remain green and runtime/version sources change together. | Existing route/backend tests plus new TUI exposure tests run unchanged; version and lock checks pass. |

## Problems this spec closes

None directly: P-124 remains the aggregate parity tracker. `PROBLEMS.md` and the current history implementation were checked on 2026-12-06.

## Out of scope

- Rewriting immediate history-record semantics or adding a second staged-rollback model.
- Changing snapshot capture, git object storage, route paths or backend response schemas.
- Keyboard shortcuts, message-selection UI, durable-history erasure or mutual exclusion claims over unrelated TUI workers.

## Final validation

Pending.
