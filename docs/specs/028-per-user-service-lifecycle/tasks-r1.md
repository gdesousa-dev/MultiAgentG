# Tasks r1 · Spec 028 · Per-user service lifecycle

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; locks, identity, startup and the relay handoff are one lifecycle contract
- **Branch:** `feat/028-per-user-service-lifecycle`, explicit base `origin/main` at `a4f2f0ce5cc263f701211c1909fabe405426e461`, worktree `.claude/worktrees/per-user-service-lifecycle`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Instance record, both locks, process identity and signal sequences, as a new infrastructure package | `src/multiagentg/infrastructure/service/__init__.py`, `state.py`, `process.py` (new); `docs/architecture/layers.md`; `tests/multiagentg/test_service_lock.py`, `test_service_process.py` (new); `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, Dependencies, Cross-cutting configuration | R4, R6, R7 (signals) | test-driven-development, work-unit-commits | pending | — |
| T2 | `mag service status/start/stop/restart`, worker lifetime lock, `--daemon-instance`, instance-bound readiness and the guide. After T1 | `src/multiagentg/infrastructure/service/lifecycle.py` (new), `state.py`, `process.py`; `src/multiagentg/presentation/cli.py`; `src/multiagentg/infrastructure/agent_server/agent_server.py`; `tests/multiagentg/test_service_lifecycle.py` (new), `test_service_lock.py`, `test_canal_token.py`, `test_p075_canal_en_vivo.py`; `docs/guides/troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1–R5, R7, R8 | test-driven-development, work-unit-commits | pending | — |
| T3 | B-15 relay of a managed worker keeps its logical instance. After T2 | `src/multiagentg/infrastructure/agent_server/relevo.py`; `src/multiagentg/presentation/cli.py`; `src/multiagentg/infrastructure/service/lifecycle.py`, `state.py`; `tests/multiagentg/test_b15_relevo.py`, `test_b15_server_env.py`, `test_service_lifecycle.py`; `docs/guides/troubleshooting.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R4, R6 | test-driven-development, work-unit-commits | pending | — |
| T4 | WSL2 real-child receipt for the three lifecycle modules, recorded in Final validation. No runtime change, no version bump. After T3 | `docs/specs/028-per-user-service-lifecycle/spec.md`, `tasks-r1.md` | — | R4, R8 | work-unit-commits | pending | — |
| T5 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 → T2 → T3 → T4, strictly. T1–T3 each bump the next free patch (6.2.209 at the base) on all eight release surfaces and regenerate `uv.lock`. T4 is repeated if a later round changes lifecycle code. Forecast: about 1,500 written lines; T2 exceeds the indicative 400 because the output, readiness and restart matrix is one behavior.

## Acceptance criteria

- **T1:** `daemon.json` holds only the R5 fields and is written atomically; lock acquire/release works on both platform paths, including release on error; a pid alone, a reused pid, a wrong UUID, start time or command sends zero signals; the graceful → 60 s wait → identity recheck → forced sequence matches R7 exactly on each platform, with the wait bound injectable in tests; the new package is declared and `mag capas --check` passes.
- **T2:** exact grammar, argv and creation flags of R2; tokens only in the one stdin frame and the returned frame, never in argv, environment, metadata or logs; ready only on a matching `daemon_instance` within 30 s; an occupied port is never adopted; foreground `mag server` holds the same lock in the state directory it serves and is never killed; the output/exit matrix of R5 byte for byte; restart keeps conversations and renews credentials; no HTTP shutdown route; worker output is bounded and redacted; the guide states the output, the platform stop behavior and the private frame.
- **T3:** `mag server set/unset env` on a managed worker followed by `status`, `stop` and `restart` works; the replacement keeps the UUID, renews pid, process-start identity and started time, leads its own process group on POSIX and writes `daemon.json` only after instance-bound readiness; a failed handoff signals nothing through the old record and returns an error; a foreground relay is unchanged.
- **T4:** the command, result and skip count (zero) from WSL2 are recorded; fake adapters are not counted.

## Exploration

- `relevo.py`: `ESPERA_S = 60.0` (:69), `_orden_del_relevo` (:211, no `--data-dir`), `lanzar_relevo` (:251, `CREATE_NO_WINDOW`, output to DEVNULL from the route).
- `cli.py`: `_argumentos_del_servidor` (:30, shared with `pair`), `_run_server` (:1558), relay record written at :1681.
- `agent_server.py`: `resolve_bind_host` (:91), `_server_info_payload` (:1442). `doctor.py`: `check_lock` probes and releases; `_try_lock` is the existing OS locking.
- `canal_token.py` has `frame`/`write`/`read`; `logs/bitacora.py` has the existing rotation and `enmascarar`.
- Risk to measure, not yet verified: `taskkill` without `/F` probably cannot close a detached process with no console, so a Windows stop would normally use the full 60 s before `/F`. Keep the decided sequence and record what is measured.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest <the test files of the task> -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_b15_relevo.py tests/multiagentg/test_b15_server_env.py tests/multiagentg/test_canal_token.py tests/multiagentg/test_p075_canal_en_vivo.py tests/multiagentg/test_doctor.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `service/`, `relevo.py`, `cli.py` server path | Touched and importer tests; token sentinel scan of argv, environment, `daemon.json` and logs |
| API contract | `agent_server.py` `/api/server_info`, `mag service` output | Route test for `daemon_instance` in managed and foreground runs; output/exit matrix |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and the scripts they call | version/release fixture only; no workflow changes | `test_release_manifest.py`, `test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

WSL2 receipt (T4), run with direct argv and no CRLF stdin:

```
wsl.exe -e env UV_PROJECT_ENVIRONMENT=<wsl-home>/.cache/uv/spec028-r1 <wsl-home>/.local/bin/uv run --locked python -m pytest tests/multiagentg/test_service_lifecycle.py tests/multiagentg/test_service_process.py tests/multiagentg/test_service_lock.py -o addopts= -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite, call a real LLM or touch a process it did not start. CI is the suite of record.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Grammar/dispatch and bind cases; T3 relay-then-status/stop/restart |
| R2 | Exact argv/flags/stdin/stdout and token sentinels, fake and real child |
| R3 | Readiness: slow, timeout, early exit, occupied port, wrong or missing UUID |
| R4 | `test_service_lock.py`: competing starts, foreground conflict, release |
| R5 | Output/exit matrix, stale and corrupt record cases |
| R6 | `test_service_process.py` identity mismatch matrix |
| R7 | Signal sequence, identity change between checks, restart renewal |
| R8 | Existing server/lock/token suites, eight-surface version tests, zero skips on Windows CI and the WSL2 receipt |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26 against the files above; no entry cites them.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-2 (keep the automatic relay), B-6 (graceful request, 60 s, recheck, forced), I-2 (WSL2 receipt, no new CI) and I-3 (whole suite, spec 019 as prerequisite); spec approved under ADR-0078 and tasks opened.
