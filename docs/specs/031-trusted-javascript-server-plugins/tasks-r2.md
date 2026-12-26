# Tasks r2 · Spec 031 · Mutable hooks and live events

- **Status:** pending base; becomes open after r1 is delivered on the same spec branch
- **Spec:** `spec.md`, revision r2; design in `design.md`
- **Developer:** one; T2's hook mounts depend on T1's supervisor and the ordered event model
- **Branch:** `feat/031-trusted-javascript-server-plugins`, continuing r1, worktree `.claude/worktrees/trusted-javascript-server-plugins`
- **Audit after this revision:** none; r3 remains not opened

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement filtered live subscriptions, abort/unload cleanup, validated app/location/options and deterministic 256-event reload queues | `src/multiagentg/infrastructure/plugins/runtime.py`, `runtime_protocol.py`, `domains.py`; `tests/multiagentg/test_plugin_runtime*.py`, event fixtures; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R9, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T2 | Implement every design-named mutable hook mount outside vendor with ordered draft validation, disposal, deadlines and stronger downstream invariants; document and synchronize release | `src/multiagentg/infrastructure/plugins/hooks.py`, existing admission/context/compaction/model/HTTP/permission/tool/shell wrappers; `tests/multiagentg/test_plugin_runtime*.py`, existing hook/gate suites; `docs/guides/plugins.md`, `docs/guides/plugin-runtime-security.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, CI workflows and the scripts they call, Cross-cutting configuration | R10, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2 so event replay and publication semantics are stable before mutable drafts cross them. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release sources plus `uv.lock` in their own runtime commit. Forecast: about 1100 written lines (T1 400, T2 700), above the indicative 400 because every hook mount needs its own invocation and malicious-output receipt.

## Exploration

- r1 supplies the real supervisor and private RPC; r2 adds no second child or event bus.
- The design mount table names admission, context, compaction, model request, native HTTP request/response, permission, tool before/after and shell creation.
- `ctx.session.hook("retry")` is excluded; replay safety means no duplicate durable admission.
- Pending events reach neither old nor candidate subscriptions; success/failure replay exactly once to the selected generation.
- Queue overflow fails the candidate; a candidate waiting on a queued event reaches the 10-second startup deadline.
- Every mount has a deletion/bypass regression and stronger secret/deny checks after transformation.
- No audit or full CI runs between spec revisions; r3 declares the final audit.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_runtime*.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_hook*.py tests/multiagentg/test_gate*.py tests/multiagentg/test_plugins*.py tests/multiagentg/test_agent_server_mount.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/scripts/test_topes_de_dependencias.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | event payloads/options, mutable drafts and every hook mount | Secret/non-public-event absence, malicious-output refusal, no duplicate admission, deadlines and cleanup tests |
| API contract | subscription iteration and all named hook operations | Per-mount invocation/deletion regressions, ordering, validated drafts, abort/disposal and replay matrices |
| Dependencies | version locks and native managed host | `uv lock --check`, per-target offline managed-child receipt and dependency audits |
| CI workflows and the scripts they call | version/release fixture and runtime receipts | Workflow/census tests, suppressions, AST duplicate scan and exact Windows/Linux fixture summaries |
| Cross-cutting configuration | eight version sources and event/resource limits | Version checks, Cargo metadata and every exact 256/10 s/30 s boundary |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or real provider traffic. CI is the suite of record; no audit starts before r3.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R9 | Filters, async iteration, abort/unload, app/location/options, success/failure replay, overflow/deadline and secret/non-public absence |
| R10 | Every mount's invocation and malicious draft, registration order, read-only ids, disposal, exceptions/timeouts and replay safety |
| R14 | Unavailable capabilities, pinned declarations, existing suites, real Windows/Linux fixtures and synchronized release/docs checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-12. P-124 remains the aggregate parity tracker and is not deleted by this revision.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-12 · r2 tasks drafted from the approved spec after all review-r1 findings were applied; implementation waits for r1.
- 2026-12-13 · Pre-opening correction: both runtime tasks now own same-commit release surfaces/versioning; the census points to the tracked version test. No implementation opened.
- 2026-12-26 · Owner decision 20 (managed runtime Node 26.15.1 LTS): T1 and T2 need no change: they reuse the runtime and arguments r1 installs. The offline managed-child receipts name version 26.15.1.
