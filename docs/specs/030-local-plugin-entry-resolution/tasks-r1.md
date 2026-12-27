# Tasks r1 · Spec 030 · Local plugin entry resolution

- **Status:** open; development done, rounds pending
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; T2 consumes the resolver that T1 builds, so the tasks are sequential
- **Branch:** `feat/030-plugin-entry-resolution`, base `feat/024-plugin-discovery` at `4dcf2e30` (spec 024 with its audit fixes), worktree `.claude/worktrees/plugin-entries`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement `PluginEntries` and the contained, non-executing resolver: bounded `package.json` read, export selection, root conventions and target rules | `src/multiagentg/infrastructure/plugins/entries.py`; `tests/multiagentg/test_plugin_entries.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1, R2, R4 | test-driven-development, work-unit-commits | done | `fe60b490` (6.2.360) |
| T2 | Attach entries to loaded plugins, discover direct `.ts`/`.js` files with inert loading and reload stamps, show parts in `mag plugin list` and document the rules | `src/multiagentg/infrastructure/plugins/cargador.py`, `registro.py`, `recarga.py`, `lifecycle.py`; `src/multiagentg/presentation/cli.py`; `tests/multiagentg/test_plugin_entries.py`, `test_plugins.py`, `test_plugins_discovery.py`, `test_plugins_lifecycle.py`, `test_plugins_recarga.py`, `test_plugins_terminal.py`; `docs/guides/plugins.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R3, R5, R6 | test-driven-development, work-unit-commits | done | the commit of this line (6.2.361) |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 before T2. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release surfaces plus `uv.lock` in their own runtime commit. Forecast: about 1000 written lines (T1 600, T2 400), above the indicative 400 because the manifest, target, suffix and direct-file matrices are substantial.

## Acceptance criteria

**T1**

- `package.json`: at most 65,537 bytes are read; 65,536 bytes is accepted, 65,537 refuses only that candidate, as do invalid UTF-8 and read errors, with no root fallback.
- Absent, malformed or non-object manifests, and a manifest failing the branch predicate, select root conventions; a selected branch with invalid `exports` refuses the candidate.
- Server tries `./server` then `.`; TUI and RPC one key each; extension inference uses the eight suffixes in order and only for extensionless misses.
- Absolute, parent, URL, package-import and symlink-escape targets are refused; nothing is executed or fetched.
- No GUI entry is detected: `./gui-experimental` and `gui-experimental.*` set nothing and `gui` is `None`.
- `PluginEntries` is frozen and slotted, with the field order, defaults and absolute resolved paths of R4.

**T2**

- The four-positional-argument `PluginCargado` form still works; existing SDK behavior is unchanged.
- Direct `.ts`/`.js` files are listed with a provisional name and pending stable id, with no SDK call, no content read and no hook; `.tsx`, directories named like files and escaping symlinks are not candidates.
- Two candidates of one name in one root give one winner in the specified order and a refusal for each other one.
- A change of mtime or size reloads a direct file; a resolution failure on reload keeps the last good one with its notice.
- `mag plugin list` prints part names, `terminal_only` and pending identity without claiming execution.

## Exploration

- `plugins/cargador.py`: `PluginCargado(name, version, path, hooks)`; `cargar` rejects non-directories and accepts any directory (the only registered vendor format matches unconditionally).
- `plugins/recarga.py`: `huella_de` returns `()` for a non-directory, so a direct file is never cached today; `Registro.cargar` already takes the loader as a parameter.
- `plugins/registro.py` after spec 024 owns candidates, precedence, alias refusal and `Cargado.origin`; `lifecycle.py` (spec 018) builds the list lines.
- Python's `json.loads` accepts `NaN` and `Infinity`, which the reference `JSON.parse` rejects: treat them as malformed (`parse_constant` raising).
- `resolve()` before every containment check; `dentro` in `registro.py` is the existing helper.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_entries.py tests/multiagentg/test_plugins.py tests/multiagentg/test_plugins_discovery.py tests/multiagentg/test_plugins_lifecycle.py tests/multiagentg/test_plugins_recarga.py tests/multiagentg/test_plugins_terminal.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_vendor_plugins.py tests/multiagentg/test_tui_plugins_terminal.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | manifest read, target containment, direct files | Touched tests; prove the read bound, containment refusals, no content read and no execution |
| API contract | `PluginEntries`, `PluginCargado`, list output | Old-constructor compatibility and unchanged existing fields |
| Dependencies | `pyproject.toml`, `uv.lock` (version only) | `uv lock --check` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite. CI is the suite of record. New and modified tests run with 0 skips; symlink cases are written for both platforms.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Read bound, UTF-8, read errors, predicate, server/dot, optional parts, whole-candidate refusal |
| R2 | Eight suffixes and order, explicit targets, refused target forms, GUI keys/files ignored, no network |
| R3 | Direct files, containment, wrong suffixes, name collisions, provisional identity, stamps |
| R4 | Field order, immutability, defaults, `name`, `terminal_only`, part map |
| R5 | Old constructor, additive entries, list output, no execution, no hooks |
| R6 | No runtime or SDK dependency, guides, version/lock, 0 skips |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26. P-124 is the aggregate parity tracker and remains open.

## Spec problems

- **Suffixes.** The live guide lists three inferred suffixes; the pinned 2.4.5 sources try eight. The pinned ones govern, as R2 says.
- **Where the suffix is inferred.** The pinned host adds it to the specifier (`name/server`), so a target written without a suffix is not completed there. R2 and the design ask for the inference on the target, and that is what is built.
- **Folders.** The pinned host accepts a target or root name that is a folder, which cannot run. R2 asks for a regular file, so a folder counts as `ERR_UNSUPPORTED_DIR_IMPORT`: no suffix is tried and the next key or name follows.
- **Deep nesting.** R1 sends a malformed manifest under the cap to the root files, but one nested past what Python can parse refuses the package: whether it is malformed cannot be known, and the refusal is the safe side. Accepted difference (A030-07).
- **Conditional `exports`.** Keys that do not start with `.` are refused, by the design's "unsupported forms fail explicitly"; R1 alone would leave every part absent in silence. Patterns (`./*`) stay ignored, as R1 says of unrecognized keys.
- **A `null` target** is a present non-string value, so it refuses the package; the pinned host reads it as not exported.
- **Declared direct files.** R3 keeps `cargador.cargar` directory-only, so a `plugins.toml` source that is a file is refused with its own reason. Specs 031 and 033 speak of declared direct files and have to say who admits them.

## Notes for the audit

- Targets with `\`, `%`, `?`, `#`, `:` or a control character are refused: the host reads a target as a URL, and on Windows `:` opens a hidden stream of a file.
- `descubrimiento.py` changes too, outside the file list of T1 and T2: it is the module that lists a root, and spec 024 created it after these tasks were written.
- The parts of a package need its folder to be the one that was checked, so it is looked at again after the load (A024-05), and `package.json` has to be the same file before and after it is opened.
- No text of `package.json` reaches a message; every output field stays escaped (A024-02).

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided I-1 (bounded read) and decision 21 (GUI format). GUI detection moved out to spec 036's redraft. Spec 030 approved under ADR-0078 and r1 tasks drafted pending the integrated base.
- 2026-12-26 · T1 and T2 developed on spec 024's branch, at 6.2.360 and 6.2.361.
