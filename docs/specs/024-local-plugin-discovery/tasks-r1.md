# Tasks r1 · Spec 024 · Local plugin discovery

- **Status:** open; development done, rounds pending
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; T2 publishes the discovery that T1 builds, so the tasks are sequential
- **Branch:** `feat/024-plugin-discovery`, base `migration/public` at `0340f056` (it already contains spec 018), worktree `.claude/worktrees/plugin-discovery`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Discover global and project plugin directories as zero-hook candidates with name precedence, later-alias refusal, containment, terminal-only exclusion and `Cargado.origin` | `src/multiagentg/infrastructure/plugins/registro.py`, `terminal.py`; `tests/multiagentg/test_plugins_discovery.py`, `test_plugins.py`, `test_plugins_recarga.py`, `test_plugins_terminal.py`, `test_vendor_plugins.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1–R6 (loader side) | test-driven-development, work-unit-commits | done | `e919c9f6` (6.2.320) |
| T2 | Carry the live workspace and the invocation cwd to the reads, add `origin` to `/api/plugins` and `mag plugin list`, make list/check/update see discovered candidates, and write the guides | `src/multiagentg/infrastructure/agent_server/sesion_viva.py`, `agent_server.py`; `src/multiagentg/infrastructure/plugins/superficie.py`, `lifecycle.py`; `src/multiagentg/presentation/cli.py`; `tests/multiagentg/test_sesion_viva.py`, `test_plugins_lifecycle.py`, `test_vendor_plugins.py`, `test_plugins_recarga.py`; `docs/guides/plugins.md`, `docs/guides/terminal-plugins.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R4, R6, R7 | test-driven-development, work-unit-commits | done | `9c974b0f` (6.2.321) |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 before T2. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release surfaces plus `uv.lock` in their own runtime commit. Forecast: about 750 written lines (T1 450, T2 300), above the indicative 400 because the precedence, containment and output matrices are substantial.

## Acceptance criteria

**T1**

- Only immediate directories of the configured plugins folder and of exactly `<cwd>/.opencode/plugins/` are candidates; wrong case, `<project>/plugins/`, nested directories and root files are not; `MAG_PLUGINS=0` reads nothing.
- A discovered candidate has `hooks=()`, every hook its files declare is refused as undeclared and none executes.
- Name precedence (explicit, project, global) runs before resolved-source deduplication; a later different-name alias adds exactly one refusal under its own name, loads nothing and consumes no cap slot.
- `nombre=` loads at most one candidate, enumerates no sibling and produces no alias refusal.
- A symlink that leaves its discovery root and an explicit source outside every allowed root are refused before any load.
- Terminal-declared ids (positive, negative, `*`, prefix) are excluded from automatic candidates only.
- `Cargado.origin` defaults to `manifest`; existing constructions still work.

**T2**

- `SesionViva.espacio()` returns `None` for an empty record; the route passes `None` with no session, never the process cwd, and ignores any query parameter.
- `mag plugin list`, `check` and `update` pass `Path.cwd()`; discovered plugins appear in list and are not unknown to check/update; `add` and `remove` load nothing.
- `/api/plugins` and `mag plugin list` carry `origin` and keep every existing field; check/update output and exit codes are unchanged.
- The guides say that discovery never authorizes a hook.

## Exploration

- `plugins/registro.py` on `main`: `cargar_declarados` sweeps only the configured folder and `_sin_declarar` turns each undeclared directory into a refusal; that sweep is what discovery replaces.
- Spec 018's branch changes the same file: public `dentro` and `resolver_origen`, and the `nombre` selector. Re-read the merged base before editing.
- Spec 018's `lifecycle.py` builds list/check/update from `_declaraciones`/`_seleccion`; discovered candidates are invisible there until those iterate the read's result.
- `cargador.cargar` accepts any directory: the only registered vendor format matches unconditionally.
- `plugins/terminal.py` `ids_declarados` expands only over ids found in the global folder; the new helper takes the candidate names from the caller.
- `agent_server/sesion_viva.py` stores the workspace as `Sesion.espacio` (empty string when none); `agent_server.py` mounts `superficie.registrar_rutas` without the session.
- `tests/multiagentg/test_plugins.py`, `test_vendor_plugins.py` and `test_plugins_recarga.py` assert today's undeclared refusal and must assert the zero-hook discovery instead.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugins_discovery.py tests/multiagentg/test_plugins.py tests/multiagentg/test_plugins_lifecycle.py tests/multiagentg/test_plugins_recarga.py tests/multiagentg/test_plugins_terminal.py tests/multiagentg/test_vendor_plugins.py tests/multiagentg/test_sesion_viva.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_tui_plugins_terminal.py tests/multiagentg/test_auth_antes_del_cuerpo.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | discovery, containment, route | Touched tests; prove zero hooks and zero execution for discovered candidates, symlink escapes refused and no caller-selected path |
| API contract | `/api/plugins`, `mag plugin` output | Existing fields asserted unchanged; `origin` is the only addition |
| Dependencies | `pyproject.toml`, `uv.lock` (version only) | `uv lock --check` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite. CI is the suite of record. New and modified tests run with 0 skips.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Exact/missing/wrong-case/nested layouts, custom global folder, root files inert, disabled |
| R2 | Zero hooks, no execution, invalid name, malformed plugin, inside/outside symlink, no network |
| R3 | Same name across levels, explicit/project/global aliases, later-alias refusal, cap boundaries, order |
| R4 | Explicit project source, wrong project/outside/relative escape, `add` refusal |
| R5 | NAME selection, sibling isolation, terminal-only exclusion, no-cwd behavior |
| R6 | Three origins in API and CLI, cwd from project and unrelated directory, registry identity, query-path non-influence |
| R7 | Single workspace source, mount tests, guides, version/lock checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26. P-124 is the aggregate parity tracker and remains open.

## Spec problems

- The spec contained the folder of a plugin but not the links inside it, which the vendored loader follows, nor `.opencode/plugins` being a link itself. Both are refused when they leave; the design says so now.
- An explicit source shared by two declarations used to load twice. R3 makes the later one an alias refusal, for `plugins.toml` entries too.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-1 (later aliases are refusals). Spec 024 approved under ADR-0078 and r1 tasks drafted pending the integrated base.
- 2026-12-26 · T1 and T2 developed on `migration/public`. The discovery on disk is a module of its own, `infrastructure/plugins/descubrimiento.py`.
- 2026-12-26 · Audit: 7 findings, all fixed. A024-01 `a7cf8d9d`, A024-02 `16119619` and `0985b952`, A024-03 `cc1564bf`, A024-04 `0985b952`, A024-05 `e74a8bca`, A024-06 `8371ea17` (6.2.322 to 6.2.327); A024-07 is tests only.
