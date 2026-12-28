# Spec 024 · Local plugin discovery

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-26 (autonomous approval under ADR-0078 after applying every review-r1 finding); B-1 decided by the owner on 2026-12-26 (option B)
- **Topic:** Discover local plugin directories in the configured global plugins folder and `<project>/.opencode/plugins/`, without authorizing their hooks implicitly.
- **Ticket:** K-4 / active completion goal / existing P-122 local-source boundary
- **Decisions:** Uses ADR-0002, ADR-0007, ADR-0013, ADR-0037 and ADR-0078. The owner’s goal requires discovery; hook authorization remains the existing explicit-declaration boundary.
- **Design:** `design.md` fixes candidate precedence, zero-hook discovered declarations, allowed roots, workspace propagation and duplicate behavior.
- **Depends on:** `fix/sesion-reinicio-pc` and spec 018 merged first, so NAME-selected lifecycle commands and strict local-source handling are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-06 | Global/project discovery, explicit-hook precedence, live-workspace route and containment tests | `tasks-r1.md` | open |

## Why

Only `plugins.toml` declarations are loaded today; undeclared directories are rejected. K-4 requires discovery in `.opencode/plugins/` and the global configuration plugins directory. Automatic discovery must not give a repository the new ability to execute plugin hooks without an explicit declaration. Discovered entries therefore carry no hook authorization, while an explicit state declaration for the same plugin remains authoritative.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | Discovery scans immediate child directories of the configured global plugins folder and optional `<cwd>/.opencode/plugins/`; it is case-sensitive and non-recursive. A bare `<project>/plugins/` directory and sibling spellings are not auto-discovered. This directory-only revision ignores root files; spec 030 adds the documented direct `.ts`/`.js` entries separately. `MAG_PLUGINS=0` still reads nothing. | Filesystem tests cover exact/missing/wrong-case/nested layouts, global custom folder, root files remaining inert in this revision and disabled behavior. |
| R2 | r1 | Each discovered directory becomes a candidate with `name=<directory name>`, its absolute source and `hooks=()`. Its name and resolved source must pass existing validation and be contained by that discovery root; symlink escapes are refused before loading. A discovered plugin’s hooks are all refused as undeclared even when its own files declare them. | Tests prove zero authorized hooks, no hook execution, invalid names, malformed plugin refusal, inside/outside symlinks and no network call. |
| R3 | r1 | Priority is explicit `plugins.toml` declarations in file order, then global discoveries in sorted directory-name order, then project discoveries in sorted directory-name order. First discard every lower-priority candidate whose name already has a winner: explicit wins over either discovery origin and global wins over project; a project plugin whose name is taken is reported as ignored in a warning (amended 2026-12-28, ADR-0089). Resolve and containment-check the remaining candidates in that order. Only then apply resolved-source deduplication; name precedence therefore always runs before source-alias handling. Selected NAME reads choose only the highest-priority candidate with that exact name and never compare its source with unselected siblings, so they load at most that one candidate and produce no sibling alias result. No resolved source is loaded twice. When two remaining different-name candidates resolve to the same contained source, the first candidate wins and each later alias adds one deterministic refusal under the later candidate's name, without loading it and without consuming the active-plugin cap. Selected NAME reads do not create alias refusals for unselected siblings. The active-plugin cap applies in that order. | Tests cover explicit/project/global aliases, inside symlinks, deterministic refusals, cap boundaries, selected NAME isolation, same-name precedence across both discovery levels, explicit overrides and stable ordering. |
| R4 | r1 | An explicit manifest source may still resolve only inside the configured global plugins folder, or additionally inside the current `<cwd>/.opencode/plugins/` when it is absolute. `mag plugin add` retains spec 018’s state-folder-only rule. A manifest path in another project or outside every allowed root is refused before loading. | Tests cover explicit project hook authorization, wrong-project/outside/relative escapes, spec-018 add refusal and exact selected-source loading. |
| R5 | r1 | `cargar_declarados` gains optional `cwd` while preserving spec 018’s `nombre` selector. Selected reads discover only the matching candidate and do not sweep/load siblings; unselected behavior includes every eligible candidate. Terminal-only plugin ids retain their existing exclusion from server discovery. | Tests prove NAME selection, sibling isolation, terminal-only exclusion, unchanged no-cwd behavior except the new global discovery and current all-candidate behavior. |
| R6 | r1 | `Cargado` carries an additive origin (`manifest`, `project-discovery` or `global-discovery`). `/api/plugins` and `mag plugin list` show that origin without changing existing fields. The route receives workspace only from the server’s live session; it accepts no caller-selected filesystem path. Global registry identity remains the resolved source path, with spec 018’s check/update/last-good rules unchanged. | Output tests cover all origins and compatibility, including CLI list/check/update invocation from a project and an unrelated directory under the design's cwd propagation contract; route tests prove live-workspace/no-workspace behavior and reject query-path influence; registry tests cover selected identity and non-mutation. |
| R7 | r1 | `SesionViva` exposes the current workspace read-only and the plugin route mount receives the existing session object. No second workspace store, remote source, package installation, `package.json` export handling (K-3), hook enable list (K-5), storage API (K-10) or desktop switch (K-11) is added. Runtime/version sources change together and guides distinguish discovery from hook authorization. | Mount/session tests prove one workspace source, existing plugin suites, version/lock checks and documentation checks pass with zero skips. |

## Official contracts checked

- `https://opencode.ai/docs/plugins/` — `.opencode/plugins/` and global-config discovery, and no automatic sibling `plugins/` directory.
- `https://opencode.ai/docs/cli/plugins/` — immediate local plugin directory layout with server/TUI parts together.

## Problems this spec closes

None directly: P-124 remains the aggregate parity tracker. `PROBLEMS.md`, K-4 and the existing P-122 boundary were checked on 2026-12-06.

## Out of scope

- Remote npm/git plugins, package.json/root-file conventions, implicit hook authorization and new configuration stores.
- Caller-selected route paths, recursive discovery, plugin storage/migrations and desktop lifecycle controls.

## Final validation

Pending.
