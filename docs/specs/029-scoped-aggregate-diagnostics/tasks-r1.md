# Tasks r1 · Spec 029 · Scoped aggregate heap and CPU diagnostics

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; residency, publication and both consumers are one security boundary
- **Branch:** `feat/029-scoped-aggregate-diagnostics`, explicit base `origin/main` at the commit that already contains specs 023 and 028 (`a4f2f0ce` does not); record that SHA here when the branch is cut; worktree `.claude/worktrees/scoped-aggregate-diagnostics`
- **Audit after this revision:** none

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | `[diagnostics] enabled` policy, closed residency admission with the three exemptions, ADR-0080 amendment | `src/multiagentg/infrastructure/diagnostics/__init__.py`, `policy.py` (new); `src/multiagentg/domain/config.py`; `src/multiagentg/infrastructure/managed_config.py`; `tests/multiagentg/test_diagnostics_policy.py` (new), `test_managed_config.py`; `docs/adr/0080-aggregate-diagnostics-with-mandatory-token-exemption.md`, `docs/adr/README.md`, `docs/architecture/layers.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R2, R8 | test-driven-development, work-unit-commits | done | `62027314` |
| T2 | Directory policy, no-overwrite publisher, heap producer, authenticated route and `mag debug heap`. After T1 | `src/multiagentg/infrastructure/diagnostics/publish.py`, `heap.py` (new); `src/multiagentg/infrastructure/agent_server/diagnostics_route.py` (new), `agent_server.py`; `src/multiagentg/presentation/cli.py`; `tests/multiagentg/test_diagnostics_publish.py`, `test_diagnostics_heap.py`, `test_diagnostics_route.py` (new); `docs/guides/troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1–R4, R8 | test-driven-development, work-unit-commits | done | `ef5d142a` |
| T3 | Log export under opt-in, admission and no-overwrite publication; CLI export publication. After T2 | `src/multiagentg/infrastructure/agent_server/mag_api.py`; `src/multiagentg/infrastructure/logs/bitacora.py`; `src/multiagentg/presentation/cli.py`; `vendor/agent-canvas/src/routes/mag-preferences.tsx`, `mag-preferences.test.tsx`, `mag-api.test.ts`; `tests/multiagentg/test_mag_api.py`, `test_logs.py`, `test_handlers_hilo.py`, `test_diagnostics_route.py`; `docs/guides/troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R2, R4, R8 | test-driven-development, work-unit-commits | done | `dd181426` |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 → T2 → T3. Specs 023 and 028 are merged first. Each runtime, packaging, tooling or CI commit bumps the next free patch on all eight release surfaces and regenerates `uv.lock`.

## Acceptance criteria

- **T1:** managed or system `false` vetoes every `true`; every matrix row admits or refuses as R2 says; a server holding only its own key, session and approval credentials admits, with none of the three read; a stored provider key refuses by name; a default server with a new conversation and no saved secret admits, and if a product-generated entry refuses it, stop and report; ADR text applied from `adr-0080-amendment.md`.
- **T2:** exact heap-v1 schema, tracer ownership and redaction; containment, link and ACL refusals; a race leaves one winner and the earlier bytes intact; 401/403 before validation in both app branches; exact success, error and CLI output.
- **T3:** the export refuses when off or with a resident provider secret, keeps its zip response and redaction, publishes in the default diagnostics directory and never overwrites; `mag logs export` keeps its destination, needs no opt-in and refuses an existing file; the Canvas button shows the refusal reason.

## Exploration

- `OH_SECRET_KEY` is always in the server environment (`cli.py` `_persistencia_vendor`); stored provider keys too (`clave_secretos.cargar_claves`).
- Routes register in `agent_server.py` `_registrar_rutas_propias` before `propias.extend`; export at `mag_api.py` `/api/diagnostico`, writer `bitacora.exportar`, second caller `cli.py` `_run_logs`.
- `tui_client.asegurar_loopback` and `token_de_entorno` exist; `diagnostics` does not import `agent_server` (R5).

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest <the test files of the task> -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_mag_api.py tests/multiagentg/test_handlers_hilo.py tests/multiagentg/test_logs.py tests/multiagentg/test_managed_config.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Canvas (T3): `cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run src/routes/mag-`

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | residency, publisher, routes, export, desktop | Touched tests; secret sentinels in output, errors and logs; zero token and key reads |
| API contract | `/api/debug/*`, `/api/diagnostico`, desktop command | Route tests in both app branches; exact schema and status matrix |
| Dependencies | `pyproject.toml`, `uv.lock`, Cargo and desktop npm locks | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and the scripts they call | workflow, audit and release fixtures | `tests/scripts` for the touched script, suppressions grep |
| Cross-cutting configuration | `[diagnostics]`, product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite or real provider traffic. CI is the suite of record; zero skips.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Policy precedence, veto, opt-in and pre-validation auth |
| R2 | Residency matrix, exemptions, export admission |
| R3 | Heap schema, tracer lifecycle, CLI |
| R4 | Filesystem, collision and race cases, export included |
| R8 (r1) | Eight-surface version tests, guide, Canvas gate |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26 against the files above; no entry cites them.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-3, B-10 and O-1; spec approved under ADR-0078 and tasks opened.
