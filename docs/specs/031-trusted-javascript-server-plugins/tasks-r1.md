# Tasks r1 · Spec 031 · Trusted local JavaScript server plugins

- **Status:** pending base; becomes open when specs 018, 024, 026, 027, 030 and 033 merge
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; T1 supplies the managed runtime consumed by T2's supervisor and T3's tools
- **Branch:** `feat/031-trusted-javascript-server-plugins`, explicit base `origin/main` after all declared prerequisites merge, worktree `.claude/worktrees/trusted-javascript-server-plugins`
- **Audit after this revision:** none; r2 and r3 remain not opened

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Build and verify the closed Node 26.15.1 (LTS) win-x64/linux-x64 distribution, production host dependencies and install/upgrade/rollback/removal transactions | `scripts/install-mag.ps1`, `scripts/build-setup.ps1`, `installer/third_party.toml`, `installer/node-release-keys.asc`, `src/multiagentg/infrastructure/plugins/js-host/package.json`, `package-lock.json`, host entry/support files; `tests/scripts/test_install_mag.py`, `test_release_manifest.py`, `test_auditoria_dependencias.py`; real PowerShell/Linux fixtures; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml` | Auth or security, Dependencies, CI workflows and the scripts they call, Cross-cutting configuration | R2, R3, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T2 | Implement explicit directory/direct-file trust, managed-child JSON-lines protocol, bounded environment/redaction and lifecycle/event-safe last-good supervisor | `src/multiagentg/infrastructure/plugins/manifiesto.py`, `registro.py`, `cargador.py`, `runtime.py`, `runtime_protocol.py`; `tests/multiagentg/test_plugin_runtime*.py`, `tests/multiagentg/fixtures/js-plugins/`; existing plugin/registry tests; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R4–R7, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T3 | Implement ordered tool transforms, schema publication, gated invocation, progress/cancellation and future snapshots with documentation/release synchronization | `src/multiagentg/infrastructure/plugins/tools.py`, existing agent tool mount, `docs/guides/plugins.md`, `docs/guides/plugin-runtime-security.md`; tool/runtime tests; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R8, R14 | test-driven-development, work-unit-commits | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2 before T3. Each task, test first. T1, T2 and T3 each increment the patch and synchronize all eight release sources plus `uv.lock` in their own runtime commit. Forecast: about 2400 written lines (T1 900, T2 1000, T3 500), above the indicative 400 because real cross-platform packaging, protocol boundaries and lifecycle matrices are substantial; correctness takes precedence.

## Exploration

- `plugins/manifiesto.py:21-23,37-49` accepts only name/source/hooks; `cargador.py:171-180` currently requires directories.
- `scripts/install-mag.ps1:933-961` uses ambient Node; `installer/third_party.toml:45-52` pins the 24.14.1 MSI that builds the Canvas. It stays; T1 adds a separate managed-runtime entry with the 26.15.1 portable artifacts.
- `domain/settings.py:81-99` and `actualizar/check.py:29-54` are notify-only; no background self-updater is introduced.
- `guardia.py:46-86` is not sufficient for every sentinel; `logs/bitacora.py` must share the new no-minimum/no-eviction redactor.
- Spec 033 injects its fake supervisor port; T2 supplies the real implementation without reopening selection semantics.
- `tests/scripts/test_workflow_canvas.py:13` and `test_auditoria_dependencias.py:195` assert 24.14.1 for the `canvas` gate and must keep passing unchanged.
- Node 26.15.1 enables `node:ffi` by default, so T2 passes `--no-experimental-ffi` to server children explicitly.
- Review r1's 6 blocks, 8 important and 2 minor are all applied; R1-R14 retain every original domain.
- No branch/worktree opens until every declared prerequisite is merged; spec 019 has its own isolated worktree.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_runtime*.py tests/multiagentg/test_plugins*.py tests/scripts/test_install_mag.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_agentes*.py tests/multiagentg/test_plugin_selection.py tests/scripts/test_workflow_canvas.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/scripts/test_topes_de_dependencias.py tests/scripts/test_auditoria_dependencias.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | trust declarations, child environment/protocol, credentials, installer keyring | Secret-sentinel matrices, default-deny environment, anonymous-pipe/generation validation, no unauthorized RPC/log/state and protected-store tests |
| API contract | official SDK context/tools and supervisor port | Pinned 2.4.5 declaration fixtures, direct-file identity, tool schemas/results, fake supervisor compatibility and unavailable-capability refusal |
| Dependencies | host lock, portable native dependencies, Python/version locks | Per-target `npm ci --omit=dev`, offline production-host execution, `uv lock --check`, dependency audits and `pytest --collect-only -q` |
| CI workflows and the scripts they call | installer/build/update scripts and workflow coverage | Real Windows PowerShell 5.1 local-artifact lifecycle, workflow/census tests, suppressions and AST duplicate-name scan |
| Cross-cutting configuration | win-x64/linux-x64 artifacts and eight version sources | Invalid/empty-PATH Windows managed-child fixtures, real Linux lifecycle with ambient Node unavailable, version checks and Cargo metadata |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite, real provider traffic or runtime package downloads. CI is the suite of record; the separate real-Linux and PowerShell 5.1 receipts are mandatory and recorded with exact counts/zero skips.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Directory/direct-file trust, id equality, inert add/list/check/update/remove and no discovery execution |
| R2 | Closed 26.15.1 artifact/signature/hash/native-package matrix, exact `process.version`, FFI off in server children and available with the flag, offline managed-child JS/TS/TSX and no PATH/Canvas/npm fallback |
| R3 | PowerShell 5.1 staged install/upgrade/rollback/offline/corrupt/removal, lock serialization and state preservation |
| R4 | Frame/request/deadline/stderr limits, malformed/flood/crash/cancel and process-tree cleanup |
| R5 | Exact Windows/POSIX environment allowlists, suspicious-value refusal and absolute managed executable resolution |
| R6 | One-character/>64/1024-capacity sentinels across Uvicorn/plugin/exception/bitacora sinks and late replacement logs |
| R7 | Setup/cleanup/disposal order, duplicate ids, successful/failed reload and last-good resumption |
| R8 | Ordered tool editors, future snapshots, schemas, gate/progress/abort and secret/nested-agent invariants |
| R14 | Capability refusals, normative pinned declarations, real cross-platform fixtures, version/lock/layer/origin/dependency/docs checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-12. P-124 is the aggregate parity tracker and remains open until every deep-audit row closes; these tasks do not delete it.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-12 · Independent review-r1 returned 6 blocks, 8 important and 2 minor; all proposals were applied and spec 031 approved under ADR-0078. r1 tasks drafted pending the integrated prerequisite base.
- 2026-12-13 · Pre-opening correction: every runtime task now owns same-commit release surfaces/versioning; the census points to the tracked `tests/multiagentg/test_version_unica.py`. No implementation opened.
- 2026-12-26 · Owner decision 20: the managed runtime is Node 26.15.1 LTS instead of 24.14.1. T1, the exploration notes and the R2 tests changed; the Canvas build and its gate stay on 24.14.1. No implementation opened.
