# Spec 008 · Gate surfaces

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 11; needs the owner's approval before work)
- **Topic:** the surfaces the execution gate does not cover yet (bash confirmations in the interface, ACP agents, MCP tools by name, message and post-tool hooks, the vendored server's Host, Origin and workspace cookie) get the behavior the owner decides.
- **Ticket:** —
- **Decisions:** [ADR-0002](../../adr/0002-loopback-by-default-and-authentication-always-on.md), [ADR-0011](../../adr/0011-vendored-agent-server-behind-mag.md), [ADR-0021](../../adr/0021-wire-the-confirmation-controls.md), [ADR-0028](../../adr/0028-execution-gate-default-rules.md), [ADR-0037](../../adr/0037-agent-surfaces-go-through-the-gate.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-044 (bash confirmations without a screen), P-040 (ACP agents outside the gate), P-042 (MCP tools by name in `permisos.toml`), P-043 (`post_tool`, `post_message` and `pre_message` hooks), P-059 (Host and Origin of the vendored server), P-060 (the vendored server's workspace cookie) | `tasks-r1.md` | not opened |

## Why

- **Bash confirmations have no screen (P-044).** The direct bash route confirms with 409 plus `POST /api/confirmaciones/<id>` (API clients). The interface avoids the 409 only for 6 exact-text probes (`domain/commands/sondas.py`); any other future call of it to `/api/bash/*` would get 409 under `preguntar`.
- **ACP agents start outside the gate (P-040).** `acp_command` of `start_conversation` launches the ACP agent's command without a decision; Docker (`DockerConversationRegistry`) and VS Code (`vscode_service`) are launched by the vendor with a command from its configuration, not from a client (documented in `infrastructure/agent_server/gate_superficies.py`). Already done on 2026-09-30: `/api/mcp/test`, the stdio MCP servers, the command hooks and the inline commands of skills go through the gate.
- **MCP tools cannot be named in the rules (P-042).** MCP tools have no per-name rules in `permisos.toml` (commit `aee62128` leaves them out: they live in `gate_ejecucion.py`).
- **Hooks that are saved but not applied (P-043).** Nobody reads `post_tool` and `post_message`; `pre_message` under `ask` lets the message through on `/v1` (there is nobody to ask); the user messages of the vendor's conversations do not go through the hook; on `/v1`, the profile's 404 and the missing-key 500 come before the hook's 403. The interface already says "it is saved, but not applied yet" for the post hooks; `pre_message = "deny"` blocks `/v1/chat/completions` (403, the brain receives nothing) and `mag comando run`.
- **Host and Origin unchecked in the vendored server (P-059).** `GET /api/conversations/search` with `Host: evil.example`, `Origin: https://evil.example` and the right key returns 200; the project's own routes return 403 for the same request (`vendor/openhands/agent_server/dependencies.py:24-36`).
- **The workspace cookie carries the key (P-060).** `vendor/openhands/agent_server/auth_router.py:39-84`: its value is the session key, with a 10-year `Max-Age`, `SameSite=None` and `Partitioned`. With CORS closed, a foreign site cannot read responses, but it can send blind GETs with the cookie.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-044: the interface works under `preguntar` through one of the two ways the entry names: a screen of pending confirmations, or a typed route for the interface's probes. | a test on the built interface shows the file tree and the scheduler working under `preguntar`. |
| R2 | r1 | P-040: ACP agents start as the owner decides at step 3: ACP left as it is; `acp_command` through the command decision (under `preguntar`, each start from the interface would get 409 with no screen, P-044); or an allowlist of known providers with the decision only for custom ones (the option the entry recommends). | a test in a separate process with the vendor starts a custom ACP conversation under `preguntar` and checks a 409 without the command being launched. |
| R3 | r1 | P-042: MCP tools can be named in `permisos.toml`, with the name and its screen as the owner decides at step 3, and the rule is wired in `gate_ejecucion.py`. | gate tests with a per-name MCP rule in each mode. |
| R4 | r1 | P-043: as the owner decides at step 3: what `deny` and `ask` mean for `post_tool` and `post_message`, or their removal from the interface; `pre_message` under `ask` (deny, 409 with confirmation, or let through); and a hook for the messages of the vendor's conversations. | tests per hook and mode. |
| R5 | r1 | P-059: as the owner decides at step 3: left as it is (the key is the gate), a middleware that checks Host and Origin against loopback (covers DNS rebinding; it must allow the Tauri origin, P-025), or Host only. | a test against the real vendor with a foreign Host (403) and a loopback one (200). |
| R6 | r1 | P-060: as the owner decides at step 3: accepted and documented, the `Set-Cookie` rewritten to `SameSite=Lax` and a short life by a middleware of the project, or the vendor patched. | a probe test that reads the `Set-Cookie` of `POST /api/auth/workspace-session`. |

## Out of scope

- The gate's default rules ([ADR-0028](../../adr/0028-execution-gate-default-rules.md)) and the `bypass` mode ([ADR-0041](../../adr/0041-bypass-mode-asks-nothing.md)).
- The Docker and VS Code launches, which the vendor makes from its own configuration (P-040's evidence).
- The command hooks and the permission mode of automation runs (spec 005 r2).

## Final validation

Pending.
