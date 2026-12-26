# Tasks r2 · Spec 034 · Live RPC events

- **Status:** pending base; becomes open after r1 is delivered on the same spec branch
- **Spec:** `spec.md`, revision r2; design in `design.md`
- **Developer:** one; T2's stream publishes what T1 emits, so the tasks are sequential
- **Branch:** `feat/034-typed-plugin-rpc`, continuing r1, worktree `.claude/worktrees/typed-plugin-rpc`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement validated `events.emit`, in-host `subscribe`/`on` with bounded queues, and the ownership and cleanup rules across reload and unload | `src/multiagentg/infrastructure/plugins/rpc_registry.py`, `runtime.py`, `runtime_protocol.py`, `js-host/`; `tests/multiagentg/test_plugin_rpc_events.py`, `tests/multiagentg/fixtures/js-plugins/rpc/`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R6–R8 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T2 | Create `GET /api/event` with credential check, `types` filter, keep-alive and per-client queue, prove it with the real 2.4.5 client and document events | `src/multiagentg/infrastructure/plugins/event_route.py`, `src/multiagentg/infrastructure/agent_server/agent_server.py`; `tests/multiagentg/test_plugin_rpc_events.py`, `test_agent_server_mount.py`; `docs/guides/plugins.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R7–R9 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release surfaces plus `uv.lock` in their own runtime commit. Forecast: about 900 written lines (T1 500, T2 400), above the indicative 400 because the subscription, overflow and reload matrices are substantial.

## Acceptance criteria

**T1**

- `emit` validates object data, refuses more than 65,536 bytes and any payload holding the session or approval token, and publishes nothing then.
- `subscribe` yields matching events only; `on` handles one at a time in order, and a throwing handler ends only its own subscription with one redacted diagnostic.
- The 257th queued event closes that subscription without blocking the emitter.
- Candidate events are discarded; disposal and unload reject later emits; only the unloaded plugin's own subscriptions close.

**T2**

- `GET /api/event` answers `text/event-stream` with one `data:` JSON line and a blank line per event, comment keep-alives and no `server.connected`.
- `types` filters by exact type; without it every `rpc.*` event is sent; nothing else travels on the stream.
- Session token and read-only key can read it; a restricted key needs `/api/event`; the approval credential is refused with 403; no credential appears in an event.
- The envelope is `{id, type, created, location:{directory}, data}`; the unit of `created` is checked against the official package before the assertion is fixed.
- The real client's `events.subscribe` and `events.on` receive the events on Windows and Linux; a plugin unload closes no stream.

## Exploration

- There is no `/api/event` route or server-wide event source today; live events are the vendor WebSockets `/sockets/events/{conversation_id}` and `/sockets/bash-events`, which stay as they are.
- If spec 031's r2 left a server-wide source for `ctx.event`, read from it instead of adding a second one.
- Mount and credential check as in r1: passed in from `_registrar_rutas_propias`.
- The official client's `maxSseEventBytes` counts decoded string length and is a client bound, not a server limit.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_rpc_events.py tests/multiagentg/test_plugin_rpc.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_plugin_runtime*.py tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_auth_antes_del_cuerpo.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | event route, mount, emit refusal | Touched tests; every credential and scope, token sentinels |
| API contract | SSE framing, envelope, SDK events | Real 2.4.5 client fixtures |
| Dependencies | `uv.lock` (version only) | `uv lock --check` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or real provider traffic. CI is the suite of record. 0 skips.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R6 | Event size bounds, token sentinels |
| R7 | Stream framing, filter, scopes, envelope, handler order and errors, overflow, no replay |
| R8 | Dispose, re-register, candidate privacy, own versus foreign subscriptions |
| R9 | Real client events on both platforms, version/lock/layer/origin/docs |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Drafted with r1 after spec approval.
