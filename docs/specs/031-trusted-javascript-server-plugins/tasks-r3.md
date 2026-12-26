# Tasks r3 · Spec 031 · Agents, commands and integrations

- **Status:** pending base; becomes open after r2 is delivered on the same spec branch
- **Spec:** `spec.md`, revision r3; design in `design.md`
- **Developer:** one; T2 shares the admission service with T1's agent readers and T3's integration callbacks
- **Branch:** `feat/031-trusted-javascript-server-plugins`, continuing r1/r2, worktree `.claude/worktrees/trusted-javascript-server-plugins`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement in-memory ordered agent transforms and editor.default over the single composite read path, with atomic publication and disposal | `src/multiagentg/infrastructure/plugins/domains.py`, existing composite agent read/list/selection/gate/factory adapters; `tests/multiagentg/test_plugin_runtime*.py`, existing agent suites; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R11, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T2 | Extract the shared application prompt-admission service and wire ACP, slash/palette and plugin execute/session.prompt through it without auto-submit or a second executor | shared application admission service, `src/multiagentg/infrastructure/plugins/domains.py`, existing ACP/command/palette adapters; command/admission tests; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R12, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T3 | Implement the exact integration/credential method list, private credential frames and protected-store transactions; finish guides and synchronized release evidence | `src/multiagentg/infrastructure/plugins/domains.py`, existing protected stores/readers, `docs/guides/plugins.md`, `docs/guides/plugin-runtime-security.md`; integration/runtime tests; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, CI workflows and the scripts they call, Cross-cutting configuration | R13, R14 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T4 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2 before T3; the shared admission/readers must be stable before integrations call them. Each task, test first. T1, T2 and T3 each increment the patch and synchronize all eight release sources plus `uv.lock` in their own runtime commit. `HANDOFF.md` is orchestrator-only and is never a developer edit surface. Forecast: about 1800 written lines (T1 500, T2 650, T3 650), above the indicative 400 because composite publication, shared admission and the closed credential matrix all need real evidence.

## Exploration

- Specs 026/027 provide built-in/state/project composition, not a second transform inventory; T1 adds only in-memory transforms and atomic snapshots.
- `agent_server/comandos.py:206-241` is a static catalog; T2 extracts real admission rather than adding a parallel renderer/executor.
- Pinned `execute(input)` does not auto-submit: callback prompt calls determine zero/one admissions.
- Exact integrations exclude command.complete and include editor/method mutation plus connection.status.
- Secret values are allowed only in named in-memory credential frames; logs/metadata/plaintext state remain clean and protected ciphertext stays authoritative.
- All revisions land before full CI, audit 1 or audit 2; r3 is the final delivery and includes final HANDOFF evidence.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_runtime*.py tests/multiagentg/test_agentes*.py tests/multiagentg/test_*comand*.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_acp_servidor.py tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_gate*.py tests/multiagentg/test_cerebros_cuentas.py tests/multiagentg/test_claves_con_permiso.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/scripts/test_topes_de_dependencias.py tests/scripts/test_auditoria_dependencias.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | agent transforms/default, admission and credential methods/stores | Hidden-profile attacks, invalid rollback, zero/one admission, protected-store ciphertext and sentinel-free logs/metadata/plaintext state |
| API contract | composite readers, slash/palette/ACP and exact integration list | Method enumeration/unavailable refusal, child/factory readers, delivery/cancellation and shared admission compatibility |
| Dependencies | version locks and native managed host | `uv lock --check`, per-target offline managed-child receipt, dependency audits and `pytest --collect-only -q` |
| CI workflows and the scripts they call | release fixture and final runtime receipts | Workflow/census tests, suppressions, AST duplicate scan and exact final Windows/Linux/PowerShell summaries |
| Cross-cutting configuration | eight version sources and orchestrator-recorded final HANDOFF | Version checks, Cargo metadata, final CI/JUnit zero-skip totals and same-SHA `mag capas --check` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or real provider traffic. CI is the suite of record; two fresh independent auditors run rounds 1 and 2 after all three revisions are delivered.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R11 | Ordered transforms, editor.default, hidden filtering, atomic publication, disposal/rollback and child/factory readers |
| R12 | Shared ACP/slash/palette/session.prompt admission, no auto-submit, delivery/errors and zero/one durable admissions |
| R13 | Exact integration list, OAuth/command outcomes, channel generation validation, permitted secret frames and protected ciphertext |
| R14 | Unavailable capabilities, normative declarations, existing suites, real Windows/Linux fixtures and final CI/docs/release checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-12. P-124 remains the aggregate parity tracker and is not deleted by this revision.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-12 · r3 tasks drafted from the approved spec after all review-r1 findings were applied; this is the final revision before the two audits.
- 2026-12-13 · Pre-opening correction: every runtime task now owns same-commit release surfaces/versioning; the census path is corrected and `HANDOFF.md` is explicitly orchestrator-only. No implementation opened.
- 2026-12-26 · Owner decision 20 (managed runtime Node 26.15.1 LTS): no task changes: r3 reuses the runtime r1 installs. The final receipts name version 26.15.1.
