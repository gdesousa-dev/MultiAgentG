# Tasks r1 · Spec 018 · Local plugin lifecycle CLI

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; manifest writing, NAME selection, reload inspection and registry lifetime are coupled
- **Branch:** `feat/018-local-plugin-lifecycle`, explicit base `origin/main` at `dd0f0f75`, worktree `.claude/worktrees/local-plugin-lifecycle`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement local lifecycle commands, strict atomic writer, selected loads, non-mutating checks, registry-lifetime tests and guides | `src/multiagentg/presentation/cli.py`; `src/multiagentg/infrastructure/plugins/lifecycle.py`, `registro.py`, `recarga.py`, `manifiesto.py`; `tests/multiagentg/test_plugins_lifecycle.py`, `test_plugins_terminal.py`; `docs/guides/plugins.md`, `docs/guides/terminal-plugins.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1–R10 | test-driven-development, work-unit-commits | done | `80f60e43`, `0f54e5b3`, `d8f84616` |
| T2 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | in progress | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 is the only implementation unit. Forecast: about 1,100 written lines, above the indicative 400 because selected loading, dry-run inspection, strict-read/fault-injection and the exit/registry matrix require extensive tests; correctness takes precedence.

## Exploration

- `registro.py:91-127` validates the manifest but returns empty on every OSError; strict writer reads must distinguish absence.
- `registro.py:143-157` resolves contained sources; `:207-293` has no NAME selector and needs the selected-read exception.
- `recarga.py:164-226` mutates changed entries, preserves only same-path last-good and gives a standalone CLI no baseline.
- `manifiesto.py:21-26,99-130` owns declaration validation and the local-source helper shared by add and loader.
- Owner chose local lifecycle on 2026-12-05; review r1's 6 blocks and 6 important findings are all applied.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugins_lifecycle.py tests/multiagentg/test_plugins_terminal.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_plugins.py tests/multiagentg/test_plugins_recarga.py tests/multiagentg/test_tui_plugins_terminal.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | Local path/source policy, manifest writer and plugin loading | Closed remote-prefix/no-network matrix, outside-path and symlink cases, source preservation and no-hook-execution tests |
| API contract | CLI grammar/output, NAME selector, registry inspection | Parser/exit matrix, selected sibling invariants, cached object/fingerprint identity and existing plugin suites |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and scripts | version/release fixture only | `tests/scripts/test_release_manifest.py`, `test_version_unica.py`, suppressions and AST duplicate-name scan |
| Cross-cutting configuration | `plugins.toml`, `MAG_PLUGINS`, product version | Disabled-mode matrix, polluted environment, strict-read faults, version checks and Cargo metadata |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite, remote plugin traffic or lifecycle hooks. CI is the suite of record.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Complete grammar and argparse/domain exit matrix |
| R2 | Relative/absolute source normalization, NAME/source duplicates and failure-byte preservation |
| R3 | List output/status, empty builtins, load failures and `MAG_PLUGINS=0` |
| R4 | Non-mutating inspection, baseline-unknown and cached identity/fingerprints |
| R5 | NAME-selected loads, sibling isolation and per-plugin multi-item update |
| R6 | Fresh/warm registry, same-path last-good, changed/missing source and malformed TOML boundaries |
| R7 | Atomic remove, source/sibling preservation, unknown NAME and disabled writes |
| R8 | Strict absent-vs-unreadable reads, parse/decode/write/replace faults and comment preservation |
| R9 | Closed remote-prefix/no-network matrix and bare-name containment |
| R10 | New/corrected guides and both CLI descriptions |

## Open problems folded in

None related: P-124 is the aggregate tracker and is not deleted by this single entry; `PROBLEMS.md` was checked on 2026-12-05.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-05 · Owner chose local lifecycle; review-r1's 6 blocks and 6 important findings are applied and the spec is approved autonomously under ADR-0078.
- 2026-12-22 · T1 delivered in `80f60e43`; audit 1 PASS on that commit, its five minor observations closed in `0f54e5b3`. Round-1 CI run 51007498093 failed one census test, fixed in `d8f84616`.
- 2026-12-26 · `origin/main` (`6d320c4a`) merged in `a2d80b63`; version 6.2.230.
