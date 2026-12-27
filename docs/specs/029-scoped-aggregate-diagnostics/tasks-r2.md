# Tasks r2 · Spec 029 · Scoped aggregate heap and CPU diagnostics

- **Status:** open
- **Spec:** `spec.md`, revision r2; design in `design.md`
- **Developer:** one; sampler and signal entry share the single-flight slot
- **Branch:** `feat/029-scoped-aggregate-diagnostics`, continued from the previous revision; same worktree
- **Audit after this revision:** none

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Ten-second CPU sampler in a worker thread, route and `mag debug cpu` | `src/multiagentg/infrastructure/diagnostics/cpu.py` (new); `src/multiagentg/infrastructure/agent_server/diagnostics_route.py`; `src/multiagentg/presentation/cli.py`; `tests/multiagentg/test_diagnostics_cpu.py` (new), `test_diagnostics_route.py`; `docs/guides/troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R2, R4, R5, R8 | test-driven-development, work-unit-commits | done | `cb961c91` |
| T2 | SIGPROF and SIGUSR1 from the server's lifespan. After T1 | `src/multiagentg/infrastructure/diagnostics/signals.py` (new); `src/multiagentg/infrastructure/agent_server/agent_server.py`, `diagnostics_route.py`; `tests/multiagentg/test_diagnostics_signals.py` (new); `docs/guides/troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R2, R6, R8 | test-driven-development, work-unit-commits | done | `c3e1a862` |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 → T2, after r1. Each runtime, packaging, tooling or CI commit bumps the next free patch on all eight release surfaces and regenerates `uv.lock`.

## Acceptance criteria

- **T1:** exactly 200 samples and the R5 profile shape with a fake clock; a schema fixture accepts it; admission runs first; the event loop answers during the capture; a second request gets 409; no forbidden frame or path data.
- **T2:** handlers do no I/O, are restored at shutdown, re-run policy and admission on the loop and keep one capture per kind; Windows and non-main-thread contexts install nothing and use route and CLI; no platform skip.

## Exploration

- Reuse r1's policy, publisher, route and CLI contracts; no second publication path.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest <the test files of the task> -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_mag_api.py tests/multiagentg/test_handlers_hilo.py tests/multiagentg/test_logs.py tests/multiagentg/test_managed_config.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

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
| R2, R4 (reuse) | Admission and publication on the CPU route |
| R5 | Fake-clock and multi-thread profile cases |
| R6 | Fake-loop handler, single-flight and responsiveness cases |
| R8 (r2) | Eight-surface version tests and guide |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26 against the files above; no entry cites them.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-3, B-10 and O-1; spec approved under ADR-0078 and tasks opened.
