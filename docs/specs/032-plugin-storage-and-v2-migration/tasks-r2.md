# Tasks r2 · Spec 032 · V1→V2 migration

- **Status:** pending base; becomes open after r1 is delivered on the same spec branch
- **Spec:** `spec.md`, revision r2; design in `design.md`
- **Developer:** one; T2's guide describes the behavior that T1 fixes, so the tasks are sequential
- **Branch:** `feat/032-plugin-storage-and-v2-migration`, continuing r1, worktree `.claude/worktrees/plugin-storage-and-v2-migration`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Inspect only the default export, refuse non-V2 definitions with a guide-linked reason without calling any export, and ship the V1, V2 and dual-export fixtures | `src/multiagentg/infrastructure/plugins/runtime.py`, `js-host/`; `tests/multiagentg/test_plugin_migration_v2.py`, `tests/multiagentg/fixtures/js-plugins/migration/`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R8, R9 | test-driven-development, work-unit-commits | pending | — |
| T2 | Write the migration guide with the closed unsupported list and the tests that parse its examples and compare its rows | `docs/guides/plugin-migration-v1-v2.md`, `docs/guides/plugins.md`, `docs/guides/plugin-runtime-security.md`; `tests/multiagentg/test_plugin_migration_v2.py` | API contract | R7, R9 | test-driven-development, work-unit-commits | pending | — |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 before T2. Each task, test first. T1 increments the patch and synchronizes all eight release surfaces plus `uv.lock` in its runtime commit; T2 changes only documents and tests. Forecast: about 500 written lines (T1 250, T2 250).

## Acceptance criteria

**T1**

- The V1 fixture is refused with a reason that names the guide, and the canary inside its exported function never runs.
- A module exporting both a V2 default and a V1 `server()` loads as V2; no named export decides.
- The V2 fixture's tool, hooks, options, cleanup/events and stored data behave the same across two host processes.

**T2**

- The guide has one row per entry of the official migration tables; the rows of R7 are marked unsupported or partial with their reason.
- Every configuration example is parsed by a test; every supported row names a capability spec 031 mounts.
- No example claims automatic code conversion; the guide links storage, runtime trust and uninstall retention, and says which token forms are not detected.

## Exploration

- Spec 031 already loads the default V2 definition and validates its stable id; T1 adds the refusal path and its reason, not a second loader.
- Importing a module runs its top level under the existing grant: the V1 fixture keeps its canary inside the function only.
- Read the official migration page when writing T2 and record the date; the normative API is `@opencode/plugin` 2.4.5.
- The origin gate (`scripts/gate_origenes.py`) rejects the reference product's capitalized name in tracked files: write package names and URLs only.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_migration_v2.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_plugin_runtime*.py tests/multiagentg/test_plugin_storage.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | default-export refusal | Touched tests; canary proof that no export is called |
| API contract | refusal reason, guide mappings | Guide-parsing tests against the mounted capability list |
| Dependencies | `uv.lock` (version only) | `uv lock --check` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite. CI is the suite of record. 0 skips.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R7 | Parsed examples, row list against the closed list and mounted capabilities |
| R8 | V1 canary, dual export, V2 receipts across two processes |
| R9 | No rewriter or V1 execution, version/lock/layer/origin/documentation checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Drafted with r1 after spec approval.
