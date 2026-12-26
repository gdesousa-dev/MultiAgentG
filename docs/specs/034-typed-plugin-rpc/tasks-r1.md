# Tasks r1 · Spec 034 · RPC contracts, calls and the HTTP route

- **Status:** pending base; becomes open when specs 024, 030, 031 and 033 merge
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; T2 routes to the registry and child domain that T1 builds, so the tasks are sequential
- **Branch:** `feat/034-typed-plugin-rpc`, explicit base `origin/main` after all declared prerequisites merge, worktree `.claude/worktrees/typed-plugin-rpc`
- **Audit after this revision:** none; r2 remains not opened

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement the parent registry and the child RPC domain: name rules, both validator kinds, registration ownership, plugin-to-plugin calls, errors, limits, token refusal, location rule and generation lifecycle | `src/multiagentg/infrastructure/plugins/rpc_registry.py`, `runtime.py`, `runtime_protocol.py`, `js-host/`; `tests/multiagentg/test_plugin_rpc.py`, `tests/multiagentg/test_plugin_runtime*.py`, `tests/multiagentg/fixtures/js-plugins/rpc/`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1, R2, R4–R6 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T2 | Expose the official call route with authentication before the body, location query and tagged envelopes, prove it with the real 2.4.5 client and document it | `src/multiagentg/infrastructure/plugins/rpc_route.py`, `src/multiagentg/infrastructure/agent_server/agent_server.py`; `tests/multiagentg/test_plugin_rpc.py`, `test_auth_antes_del_cuerpo.py`, `test_agent_server_mount.py`; `docs/guides/plugins.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R3, R9 | test-driven-development, work-unit-commits | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release surfaces plus `uv.lock` in their own runtime commit. No audit or full CI runs between the revisions. Forecast: about 1500 written lines (T1 1000, T2 500), above the indicative 400 because the schema, envelope, lifecycle and limit matrices are substantial.

## Acceptance criteria

**T1**

- Id, method, event and error names follow R1's patterns and lengths; `events` as a method and `rpc.` errors are refused by the parent.
- JSON Schemas are validated in the parent with no `$ref` fetch; Standard Schemas in the child, including transforms; no npm dependency is added.
- One owner per `(location, id)`; plugin calls accept only `{signal}` and reject with the plain error object; a plugin's own RPC goes through the parent.
- Each limit is accepted at the value and refused one above, with R6's error type, without failing the plugin or calling the handler for an oversized input.
- A token inside a payload refuses the operation; payloads are never rewritten.
- Quiesced, preparing, unloaded and crashed generations answer `rpc.unavailable`; timeout answers `rpc.internal`; late results are discarded; failed replacement restores last-good.

**T2**

- Exact status and envelope for every case of R3 and R4; a non-object body is 400, never 422.
- Missing credential is refused before the body is read; read-only, restricted and approval credentials behave as R3 says.
- Every location form of R3 is accepted or refused as written; all refusals of a location answer the same message.
- The real client's recorded request and its error decoding match, with spaces and non-ASCII paths, on Windows and Linux.

## Exploration

- `infrastructure/agent_server/agent_server.py`: `_check_bearer_or_401`, `_AuthAntesDelCuerpo` (protects only the routes collected in `propias`) and `_registrar_rutas_propias`; a route added after `propias.extend` is not covered.
- `infrastructure/plugins/superficie.py` shows the pattern: the mount passes the credential check in, so the package does not import the agent server.
- `infrastructure/api/limite_cuerpo.py` answers 413 above 32 MiB before this route.
- `agent_server/sesion_viva.py`: one live workspace; `espacio()` comes from spec 024.
- `jsonschema>=4.25.0,<5.0.0` is already a runtime dependency; `@opencode/client` 2.4.5 comes with the pinned `@opencode/plugin`.
- Spec 031 leaves `ctx.rpc` as an explicit unavailable capability; T1 replaces that refusal and its test.
- The child host runs on spec 031's managed Node 26 LTS runtime; add no second runtime or listener.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_rpc.py tests/multiagentg/test_plugin_runtime*.py tests/multiagentg/test_auth_antes_del_cuerpo.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_plugins*.py tests/multiagentg/test_sesion_viva.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/scripts/test_auditoria_dependencias.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | route, mount, registry, token refusal | Touched tests; auth-before-body, every credential and scope, token sentinels |
| API contract | envelopes, location query, SDK surface | Real 2.4.5 client fixtures and pinned declarations |
| Dependencies | `uv.lock` (version), host lock if touched | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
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
| R1 | Names and lengths, both validator kinds, invalid schemas, remote `$ref`, event payload types |
| R2 | Handlers, ownership, same/cross-plugin calls, refused options, disposal |
| R3 | Envelopes, bodies, location query, auth order, scopes, recorded client request |
| R4 | Call counts, transforms, declared and unknown errors, taxonomy |
| R5 | Live workspace only, identical refusals, stale workspace, no discovery |
| R6 | Cancel, timeout, quiesce, replacement, limits, token sentinels |
| R9 | Real client on both platforms, version/lock/layer/origin/dependency/docs |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26. P-124 is the aggregate parity tracker and remains open.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Every review-r1 finding applied; owner chose O-1 option A. Spec 034 approved under ADR-0078 and r1/r2 tasks drafted pending the integrated base.
