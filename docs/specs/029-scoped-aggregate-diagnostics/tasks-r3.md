# Tasks r3 · Spec 029 · Scoped aggregate heap and CPU diagnostics

- **Status:** open
- **Spec:** `spec.md`, revision r3; design in `design.md`
- **Developer:** one; bundle, page and gates ship together
- **Branch:** `feat/029-scoped-aggregate-diagnostics`, continued from the previous revision; same worktree
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Desktop command, native action, page and bundle with their desktop-local tests | `desktop-tauri/src/diagnostics.rs` (new), `main.rs`, `motor.rs`; `desktop-tauri/ui/diagnostics.js`, `diagnostics.html` (new); `desktop-tauri/package.json`, `package-lock.json`, `vitest.config.js`, `tests/diagnostics.test.js` (new); `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R2, R4, R7, R8 | test-driven-development, work-unit-commits | done | `01948f31` |
| T2 | Desktop tests and audits inside the existing seven gates, and the guides. After T1 | `.github/workflows/tests.yml`; `scripts/auditar_dependencias.py`, `scripts/auditoria_excepciones.toml`; `tests/scripts/test_workflow_canvas.py`, `test_auditoria_dependencias.py`; `docs/guides/runner.md`, `troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | CI workflows and the scripts they call, Dependencies, Cross-cutting configuration | R8 | test-driven-development, work-unit-commits | done | `85c0246a` |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | done | `994a28a0`..`63ae898e` |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 → T2, after r2. Each runtime, packaging, tooling or CI commit bumps the next free patch on all eight release surfaces and regenerates `uv.lock`.

## Acceptance criteria

- **T1:** only the R7 entries and keys; numeric metrics need no residency admission; a server policy or residency refusal gives a bounded server `error` and a `partial` bundle; no success publishes no ZIP; no-overwrite; the session token object is never inspected; the metrics adapter and interval of each supported OS are defined and tested; button → command → ZIP → status.
- **T2:** the canvas gate installs, type-checks and runs the desktop Vitest project and `cargo test --locked` with pinned toolchains; both new locks are audited; still seven gates; guides give commands, formats, statuses and refusals.

## Exploration

- `desktop-tauri` has no npm project today; the CI canvas job covers only `vendor/agent-canvas`; `ui/` is the `frontendDist`.
- If `CLAUDE.md` section 5 needs the new gate commands, the orchestrator decides that edit.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest <the test files of the task> -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_mag_api.py tests/multiagentg/test_handlers_hilo.py tests/multiagentg/test_logs.py tests/multiagentg/test_managed_config.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Desktop (T1, T2): `cargo test --locked --manifest-path desktop-tauri/Cargo.toml` and, in `desktop-tauri`, `npm ci && npx vitest run`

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
| R2, R4 | Numeric-only boundary and no-overwrite ZIP |
| R7 | Rust unit tests and `diagnostics.test.js` archive matrix |
| R8 (r3) | Workflow and audit tests, eight-surface version tests, guides |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26 against the files above; no entry cites them.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-3, B-10 and O-1; spec approved under ADR-0078 and tasks opened.
