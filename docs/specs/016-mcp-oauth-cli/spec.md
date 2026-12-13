# Spec 016 · MCP OAuth auth/logout CLI

- **Status:** in progress
- **Approval:** owner, 2026-12-05 ("Approve spec 016 (Recommended)")
- **Topic:** Complete I-13 by adding `mag mcp auth` and `mag mcp logout` over the existing OAuth routes and encrypted state store.
- **Ticket:** I-13 / B-10
- **Decisions:** Uses [ADR-0002](../../adr/0002-loopback-by-default-and-authentication-always-on.md), [ADR-0037](../../adr/0037-agent-surfaces-go-through-the-gate.md) and [ADR-0061](../../adr/0061-secrets-in-the-protected-store.md). Creates none.
- **Design:** `design.md` covers the three-route flow, callback paste, state persistence/clearing and secret-free output.
- **Depends on:** `fix/sesion-reinicio-pc` merged first so I-12 and the current CI fixes are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-04 | MCP OAuth auth/logout CLI, persisted credential-state reporting and bounded secret-free flows | `tasks-r1.md` | not opened |

## Why

`mag mcp list/add/remove` already exists, including local/remote servers and static OAuth client credentials. I-13 remains partial because there are no `auth` or `logout` subcommands, no product wrapper for the callback route, no writer for acquired `auth.state`, and no product primitive to clear it.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | `mag mcp [--state-dir DIR] auth NAME [--url URL]` and `mag mcp [--state-dir DIR] logout NAME` are available beside list/add/remove. Both take exactly one configured server name. `auth --url` defaults to `http://127.0.0.1:8082`, accepts only loopback URLs admitted by `tui_client.asegurar_loopback`, and reads the session token from `MAG_AUTH_TOKEN`; neither command accepts a token argument. The fallback usage text is exactly `uso: mag mcp {list,add,remove,auth,logout}`. | Parser and usage tests cover both command forms, the default and explicit `--url`, missing/extra names, and rejection of a non-loopback URL. |
| R2 | r1 | `auth` drives start/status/callback through the running loopback server with the existing token headers, no proxy and no second server; the person pastes the loopback callback URL without a popup. The start body uses the named stored remote OAuth2 server and its complete static/dynamic auth configuration. | Fake-server tests assert all three routes, the exact canonical start and callback payloads, both token headers, stored-server validation and unreachable-server behavior. |
| R3 | r1 | Acquired OAuth state is persisted through the existing encrypted vendor settings store under `auth.state`. The CLI never prints raw OAuth errors, HTTP details, response bodies, the full callback URL, its authorization code, tokens, client secrets or `oauth_state`; the authorization URL returned by start is the only URL printed for the user to open. | State-dir subprocess tests check persisted state and use sentinel access/refresh tokens, static/dynamic client secrets, a full callback URL and a distinct callback authorization code. They assert absence from stdout, stderr, argv and plaintext `settings.json` after every success and failure form. |
| R4 | r1 | `logout` atomically removes the complete `auth.state` object (`tokens`, `client_info`, and `token_expires_at`) from NAME while preserving the server entry, sibling settings, `auth.strategy="oauth2"`, and the complete static `auth.authentication` block, including client ID, static client secret, and scopes. An unknown NAME or a non-OAuth server exits 1 without writes. An OAuth server already without `auth.state` exits 0 without rewriting the file. Store failures exit 1 with the prior persisted content unchanged. | Tests cover all three state fields, static authentication and sibling preservation, unknown/non-OAuth refusal, idempotent logout, and store failure. |
| R5 | r1 | `mag mcp list` reports persisted OAuth credential state, not live connection health: append `oauth=not-required` for non-OAuth servers, `oauth=pending` for an OAuth server without `auth.state`, and `oauth=succeeded` for an OAuth server with nonempty `auth.state`. `authorizing` and `failed` are current-job states printed only by `auth`; they are not persisted or reconstructed by `list`. `auth` prints the vendor's pending/authorizing/succeeded/failed status words without printing the `oauth_state` field name, JSON, or any of its values. | Tests cover all three list projections and all four current-job statuses, verify that list performs no MCP/OAuth probe and that output contains no token state. |
| R6 | r1 | Invalid callbacks, blank/EOF callback input, failed OAuth jobs, malformed succeeded responses, callback-ready or terminal-state timeouts and unreachable servers exit 1 without partial state writes or secret disclosure. Errors use fixed safe messages selected from the operation, HTTP status, vendor status and `error_kind`. | Failure-path tests inspect exit codes, safe output and unchanged persisted state for every named failure, including all callback/token/client-secret sentinels. |
| R7 | r1 | An explicitly supplied state directory always wins over inherited `OH_PERSISTENCE_DIR`, including when it equals the default state directory. Only an omitted flag honors inherited persistence. The running server and CLI must use the same state directory and `OH_SECRET_KEY`; cross-store/cross-key transfer is out of scope and invalid returned state leaves the selected store unchanged. No test depends on ambient user state. | Subprocess tests use two non-default state dirs and an explicitly polluted environment, then repeat auth/logout/list with an explicitly named default state dir and a different inherited store. Every test sets `MULTIAGENTG_HOME` to a temporary directory and asserts that no ambient user store is read or written. |
| R8 | r1 | The change reuses existing routes and TUI behavior without vendor edits or a second OAuth flow; runtime changes bump every product-version source together. | Existing TUI MCP tests stay green and version-consistency/lock tests pass. |

## Problems this spec closes

None: `PROBLEMS.md` was reviewed on 2026-12-04. P-124 is the aggregate parity tracker and cannot be closed by this single entry; no other open entry names this scope.

## Out of scope

- Rebuilding OAuth routes, TUI `/mcps`, provider accounts or a browser popup service.
- New OAuth providers, remote non-loopback callback listeners or credentials in argv/preferences.
- Removing an MCP server entry during logout.
- Live connection-health probes in `mag mcp list` and cross-store/cross-key OAuth-state transfer.

## Final validation

Pending.
