# Spec 013 r1 · Dead code — execution record (P-034)

- **Spec:** [`spec.md`](spec.md) (revision r1, requirement R1).
- **Owner decision executed:** P-034, 2026-11-07
  (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 2):
  *for each module without a caller: identify its function, check equivalences,
  connect, merge, rebuild or delete only if it is really duplicated or
  unnecessary. Nothing is deleted automatically for having no caller; one source
  of truth per function.* Nothing is deleted for good before it is shown to be
  obsolete, duplicated, unviable or legally non-redistributable; what has no
  equivalent is kept.
- **Branch:** `fix/p034-dead-code-analysis`, cut from `origin/main` (`b2309d47`).
- **Status of the revision after this work:** the four demonstrable verdicts are
  executed (three surfaces retired with guards); the three modules that cannot
  be proven are kept and documented below, waiting for the owner's decision on
  where they connect.

## How the list was measured

The product has a single entry point — the console script
`mag = multiagentg.presentation.cli:main` (`pyproject.toml`); the desktop app
runs `mag server`, and the installer runs `mag` commands. The measurement walks
the static import graph from that entry point, with Python's own semantics
(`import a.b` pulls `a` and `a.b`; `from a.b import c` also pulls `a.b.c` when
that submodule exists) and treats a module with no path from the entry point as
a module with no production caller. A module reached by its own tests only is a
caller-less module; a module reached as a **script** (`python <file>.py`) or by
the API surface is not, so both entry shapes were checked by name first:

- Dynamic imports in `src/` load only vendored modules
  (`infrastructure/automatizaciones/lanzador.py` and `servicio.py` import
  `openhands.*` by name), so no product module is reachable dynamically.
- `infrastructure/automatizaciones/lanzador.py` is spawned **by path**
  (`infrastructure/automatizaciones/ejecutor.py` builds
  `Path(__file__).with_name("lanzador.py")` and runs it with the product's
  Python): it is a production entry, not a dead module, and it is excluded from
  the list.
- Nothing in `scripts/` or `desktop-tauri/` references the modules below.

The measurement on `b2309d47` found 30 caller-less modules (4,646 lines) and
re-produces spec 013's own table (its six packages plus the stub app, measured
at `95848411`, still hold), and it adds two modules the spec's package-level
count could not see because they are loose files: `application/confirmation.py`
and `infrastructure/shell_env.py`.

## The verdict, module by module

Lines are counted on `b2309d47`, the branch's base.

### Retired — the function has one wired source of truth (3 surfaces)

| Module | Files / lines | Declared function | Bucket and evidence | Action |
|---|---|---|---|---|
| `application/loops/` | 4 / 548 | Detect the known stuck loops (same action + same observation, same action + same error, self-talk, alternating pair) over a bounded window of the history, and nudge once before cutting | **duplicated**: the production conversation of the vendored agent server runs the same detector by default (`stuck_detection=True`; the detector is constructed in the vendored conversation's loop). Measured against the wired detector: 93.8% line-level similarity and an identical public symbol set (`StuckDetector`, `MAX_EVENTS_TO_SCAN_FOR_STUCK_DETECTION = 20`, `StuckDetectionThresholds` with the same defaults) | Deleted with `tests/multiagentg/test_context_stuck.py`. Guard: `test_p034_dead_code.py::test_the_loop_detector_without_a_caller_stays_retired` |
| `infrastructure/git/` | 10 / 2,092 | Read what changed in a real repository (status, diff against a ref, history, a commit's changes) with no network and no writes, plus a cached clone with a lock | **duplicated**: the vendored agent server serves the git routes the canvas calls (`/git/changes`, `/git/diff`, `/git/commits`, mounted in its api) and every `git` it launches goes through the hardened wrapper `infrastructure/git_seguro.py`, which wraps the vendored execution points. Measured against the wired surface: the public symbols of each file match one to one (94%, 74%, 93%, 73% and 71% line similarity per file pair; identical symbol sets; the redaction and path helpers also exist in the wired tree) | Deleted with `tests/multiagentg/test_git_cached.py` and `test_git_read.py`; the default-branch test that used its helper left `test_p090_aislamiento.py` with the package; the layer checker's example paths were re-pointed. Guard: `test_the_git_reading_package_without_a_caller_stays_retired` |
| `infrastructure/api/server.py` (app factory) | 328 of 385 removed (file kept at 57) | The app factory of the product's first code-session surface: 10 routes + SSE over the `CodeStore` port | **obsolete**: production serves `create_app_for_mag` of `infrastructure/agent_server` (`mag server`, `cli.py`), and no client calls the retired routes (the canvas's file surface is the vendored `/api/file/*`). The factory carried a simulated turn (a fake 202 whose own comment said the real one would start a run), a five-heartbeat SSE and a hard-coded model. `ServerConfig` is production-used (`cli.py` builds it for the bind check and the state dir) and `MinimalServer` drives the security tests without FastAPI: both stay | Factory, routes, UI contract and FastAPI shim deleted; `infrastructure/api/__init__.py` stopped re-exporting the dead factory; the UI port was removed from the layer checker's port inventory (it no longer exists). Guard: `test_the_legacy_code_session_app_stays_retired` |
| `application/confirmation.py` | 1 / 77 | Turn the domain policy's `should_confirm` bool into the confirmation question of the session's item list (`CodePrompt`) | **obsolete**: it belonged to the same retired session design; the product asks for confirmation through the execution gate with the domain policy (`domain.risk`), and nothing but its two tests called it | Deleted with `test_confirmation_prompt.py`; `test_safety_shell.py`'s acceptance cases now lock the live decision (risk classified, `ConfirmRisky` asks or does not). Guard: `test_the_retired_session_confirmation_prompt_stays_gone` |

Net effect on `src/`: 3,045 lines of production code removed, 542 lines of
tests removed with the retired surfaces, and one guard file added
(`tests/multiagentg/test_p034_dead_code.py`, 101 lines). Every guard was red
before its change and green after it.

### Kept — the verdict cannot be proven, so they stay (3 modules)

| Module | Files / lines | Declared function | Bucket and evidence | Why it stays |
|---|---|---|---|---|
| `application/repomap/` + `infrastructure/repomap/` | 7 / 1,352 | Tell the agent what a repository holds without reading it whole: symbols with tree-sitter, a reference graph ordered with PageRank under a token budget, deterministic and cached on disk | **no caller but useful, not connectable without a product decision**: it works and its behavior is locked by `test_context_repomap.py`; there is no equivalent in the vendored tree (measured: no repo-map or PageRank module there) and its ports are part of the architecture's port inventory. What is missing is a consumer: no spec, plan or canvas route asks for a repo map in the agent's context, and connecting it would change what every conversation sends to the model — a product decision, not a mechanical wiring | The owner's order puts *connect* first and *delete* last, and its bar for deleting requires proof. There is no proof of duplication or obsolescence, so it is kept until the owner says where it connects |
| `infrastructure/runner/` | 4 / 390 | The lifecycle of the product's own child processes: spawn with a managed environment, a pid registry cleaned at exit, and a cross-platform advisory lock | **not determinable**: no caller and no equivalent in the vendored tree, but the places that do spawn children in production (`ejecutor_python`, the automations executor, the installer, the execution gate) each spawn inline with their own caps and kill logic. Whether the product wants one shared runner is a decision nobody has taken; that it is obsolete cannot be shown either | Kept under the same rule: no proof either way |
| `infrastructure/sidecar/` + `infrastructure/shell_env.py` | 3 / 112 | A managed child: launch it, wait for its ready by polling `/api/server_info`, and kill it on close | **no caller; the function is performed in production by a different layer**: the desktop app launches `mag server` as a windowless child, polls the same route and terminates it on close (`desktop-tauri/src/motor.rs`), and spec 003 lists the sidecar among the capabilities the plan considers done. There is no Python-side launcher of a managed child today | One implementation lives in the desktop's own layer, which is not the same source of truth the owner's rule speaks of (a Python module the product could still need); with no proof that no Python-side managed child will ever be needed, it is kept |

## What this revision leaves open

- **Where the repo map connects.** Kept until the owner decides the agent's
  context carries a repo map; the module, its tests and its ports are intact.
- **The runner and the sidecar verdicts.** Both kept; a future owner decision
  can connect, merge or retire them.
- **`docs/architecture/layers.md` inventory.** Its two inventory rows count
  files per layer (`application` says 35, `infrastructure` says 75 — both were
  already off before this revision). After this work the real counts are
  `application` 32 and `infrastructure` 82. The file is outside this revision's
  edit surface; the orchestrator updates it.
- **The release version.** A runtime-code change bumps the version, and the
  single-version gate (`test_version_unica.py`) needs the same figure in
  `installer/install-mag-online.iss`, `.github/ISSUE_TEMPLATE/bug-report.yml`,
  `desktop-tauri/tauri.conf.json`, `desktop-tauri/Cargo.toml` and
  `desktop-tauri/Cargo.lock` — all outside this revision's edit surface. The
  bump is left to the release step; `pyproject.toml` and `uv.lock` stay at the
  version they had.

## Verification

Run on the branch's last commit (Windows, Python 3.14, `uv run --locked`):

- `uv run --locked ruff format --check tests src` → `312 files already formatted`
- `uv run --locked ruff check tests src` → `All checks passed!`
- `uv run --locked ty check --python-platform linux` → `All checks passed!`
- `uv run --locked mag capas --check` → `[ ok ] capas: R1..R6 se cumplen`
- `git grep -nE '# type: ignore\|# ty: ignore\|from __future__ import annotations' -- '*.py' ':(exclude)vendor'` → no match (gate clean)
- `uv run --locked python scripts/gate_origenes.py` → exit 0
- Affected test files, all green:
  - `tests/multiagentg/test_p034_dead_code.py` → 4 passed (each guard red on its parent commit)
  - `tests/multiagentg/test_safety_shell.py`, `test_ui_vendored.py`,
    `test_auth_no_ascii.py`, `test_slice3_security.py` → 112 passed together
  - `tests/multiagentg/test_capas.py` → 18 passed
  - `tests/multiagentg/test_p090_aislamiento.py` → 3 passed
  - `tests/multiagentg/test_git_propio_seguro.py` → 21 passed
  - `tests/multiagentg/test_agent_server_mount.py` → 38 passed
  - `tests/multiagentg/test_version_unica.py`, `test_aprobacion_credencial.py`,
    `test_mag_api.py` → 48 passed

The suite of record is CI's; per the task's instruction the full `pytest` run
was not executed locally — the affected files above plus the mechanical gates
were.
