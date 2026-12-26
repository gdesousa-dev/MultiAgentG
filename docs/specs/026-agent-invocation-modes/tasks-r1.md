# Tasks r1 · Spec 026 · Agent invocation modes and subagent registry

- **Status:** open
- **Spec:** `spec.md`, revision r1 (R1–R4); design in `design.md`
- **Developer:** one; T1 and T2 share the schema, the loader and the gate, so they run in order
- **Branch:** `feat/026-agent-invocation-modes`, base `origin/main` (checked at `a4f2f0ce5cc263f701211c1909fabe405426e461`, version 6.2.209), worktree `.claude/worktrees/agent-invocation-modes`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Split invocation and execution: schema, legacy aliases, mixed-form refusal, raw fusion, canonical write, warning, gate on execution, guide, version bump | `src/multiagentg/domain/agent_def.py`; `src/multiagentg/infrastructure/agent_server/mag_api.py`, `gate_ejecucion.py`; `tests/multiagentg/test_agent_invocation.py` (new), `test_agentes.py`, `test_agentes_extension.py`, `test_gate_ejecucion.py`, `test_capa_proyecto.py`; `docs/guides/agents.md` (new); `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | API contract, Auth or security, Dependencies, Cross-cutting configuration | R1, R2 | test-driven-development, work-unit-commits | done | `194e6cf7` |
| T2 | Invocation eligibility: listings, `leer_contexto` call kinds, primary check on state write and at use, fail-closed gate, version bump | `src/multiagentg/application/command_gate.py`; `src/multiagentg/infrastructure/agent_server/mag_api.py`, `gate_ejecucion.py`, `headless.py`; `tests/multiagentg/test_agent_invocation.py`, `test_gate_ejecucion.py`, `test_command_gate.py`, `test_headless_run.py`, `test_mag_api.py`, `test_agent_server_mount.py`, `test_acp_servidor.py`; `docs/guides/agents.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R3, R4 | test-driven-development, work-unit-commits | done | `6b5c6efc`; security follow-up `a827a8b6` |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | R1–R4 | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1, then T2. Each is one commit with its tests, documentation and its own version bump: the next free version above `origin/main` and every open branch and PR at that moment (branches in flight already reserve numbers after 6.2.209), `uv.lock` regenerated, installer BOM preserved.

## Acceptance criteria

### T1
1. `mode` accepts `primary`, `subagent`, `all` (omitted: `primary`); `execution` accepts `plan`, `build` (omitted: `build`); `mode` is no longer required and `permission` still is.
2. Legacy `mode=plan|build` alone yields `primary` with that execution; the file bytes are unchanged and one warning is logged per process for each file, agent id and legacy value.
3. A merged table with a legacy `mode` and an explicit `execution` raises `AgentDefinitionError`, for equal and different values, including base `execution=plan` overridden by legacy `mode=build`.
4. Base legacy `mode=plan` overridden by `mode=subagent` yields execution `build`; `fusionar` expands no alias and adds no default.
5. `guardar_agentes` and `_agente_como_diccionario` emit `mode` and `execution`; write then read gives the same definition.
6. The gate's plan/build refusals follow `execution`.
7. `docs/guides/agents.md` documents both axes, the migration and the refused mixed form.

### T2
1. `listar_principales` returns visible, enabled primary/all agents; `listar_subagentes` visible, enabled subagent/all agents; `leer_agentes` still returns every definition.
2. `leer_contexto(cwd, agent_id=None, invocation="primary")` accepts only `primary` or `subagent`; `all`, any other value, an empty or blank id, and a subagent call without an id fail closed before rules and hooks.
3. An explicit id that is unknown, disabled or of the wrong mode is denied and never falls back to the global definition. A hidden definition stays valid by explicit id.
4. `start_conversation`, `start_acp_conversation` and headless refuse an ineligible primary (including a project override of a valid state id) before the vendor start or the model resolver is called.
5. `PUT /api/prefs` rejects an unknown, disabled, subagent-only or project-only `agent.definition` with the file unchanged; it accepts a primary/all id and an empty value.
6. `mag run --agent <project-only primary>` still runs.

## Exploration

- `domain/agent_def.py:43-58` is the closed field set, `:129-140` types `mode` as `AgentMode`, `:305-361` requires `mode`, `:364-428` is the raw fusion.
- `mag_api.py:390-394,485-499` hold `_AVISADOS`, `_REGISTRO` and the preference-key warning; `:948-1007` load and list; `:1010-1089` serialize; `:1359-1363` is `PUT /api/prefs`.
- `gate_ejecucion.py:183-262` is `leer_contexto` (`agente=defn.mode` today); `_envolver_conversaciones` wraps both conversation starts; `:1659-1680` applies the selected overlay.
- `headless.py:221-252` is `_agente_declarado`; `:332-358` writes the run's selection through `guardar_prefs`; `acp_servidor.py:950-970` calls both.
- `command_gate.py:158-189` is `ContextoDePuerta`; it has no wrong-invocation reason yet.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_agent_invocation.py tests/multiagentg/test_agentes.py tests/multiagentg/test_agentes_extension.py tests/multiagentg/test_gate_ejecucion.py tests/multiagentg/test_command_gate.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_capa_proyecto.py tests/multiagentg/test_headless_run.py tests/multiagentg/test_mag_api.py tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_acp_servidor.py tests/multiagentg/test_doctor_config.py tests/multiagentg/test_vendor_codemode.py tests/multiagentg/test_vendor_mcp_superficies.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone:

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `gate_ejecucion.py`, `command_gate.py` | Gate tests; prove every refusal happens before rules, hooks, vendor start and model resolution |
| API contract | `mag_api.py` agent shape and `PUT /api/prefs` | Round-trip and route tests; a vendored-server start probe |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite or real provider traffic; CI is the suite of record.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Canonical values and combinations, both aliases, mixed-form refusal, warning once (same file twice, two agents, project override), source bytes |
| R2 | Fusion override pairs, scalar/request/rules fusion, canonical round trip, gate execution |
| R3 | Listings, server/headless refusal with zero model calls, `PUT /api/prefs` matrix |
| R4 | Call kinds, explicit/global/missing ids, wrong mode, disabled, unknown, own rules, no parent fallback. The factory-entry half of R4 (vendor names, collisions, zero vendor calls) is verified in r2 with the bridge |

## Open problems folded in

None related: P-124 is the aggregate parity tracker and this revision does not delete it.

## Spec problems

None yet.

## Deviations

Taken by the developer where the text did not settle a point; none is accepted by an audit yet.

- The worktree is `.claude/worktrees/invocation-modes` on top of `0f034288`, and the versions are
  6.2.245 upwards, as assigned at the start.
- Where the preferences of a directory cannot be read, a conversation start is not refused: there is
  no selection to judge, and the gate already asks for everything then, as before this spec.
- A refusal of `agent.definition` repeats the selection only when it has the shape of an agent name,
  and the write is judged after the schema, which accepts no `{env:}`/`{file:}` reference in that
  key. Found by the security review of `6b5c6efc`, which resolved the reference and echoed it.
- A consequence of the mixed-form refusal: since every write carries `execution`, a project layer
  with a legacy `mode` over a written agent is refused. The test that overrode with `mode = "build"`
  now uses `execution`.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-1 (option B), B-4 (option B) and B-7 (option A, delivered in r2); spec approved under ADR-0078; tasks r1 written.
