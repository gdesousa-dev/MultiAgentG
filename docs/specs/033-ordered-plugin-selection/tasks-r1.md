# Tasks r1 · Spec 033 · Ordered plugin selection

- **Status:** pending base; becomes open when the declared dependencies (specs 018, 023 and 024) merge, and spec 030 with them because T3 extends its list fields, and the questions of "Spec problems" that block a task are answered
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; each task consumes what the previous one builds, so they are sequential
- **Branch:** `feat/033-ordered-plugin-selection`, explicit base `origin/main` after the declared dependencies merge, worktree `.claude/worktrees/ordered-plugin-selection`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Extract the pure grammar, matcher and last-match decision into the domain and make the terminal family delegate to them, with its inventory, order and options unchanged | `src/multiagentg/domain/plugin_selection.py`; `src/multiagentg/infrastructure/plugins/terminal.py`; `tests/multiagentg/test_plugin_selection.py`, `test_plugins_terminal.py`, `test_tui_plugins_terminal.py`; `docs/architecture/layers.md` if it lists domain modules; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | API contract, Cross-cutting configuration | R1, R5 (terminal), R6 (terminal), R8 | test-driven-development, work-unit-commits | pending | — |
| T2 | Extend the state manifest with dotted ids, `control`, `options` and `runtime`, and read the control-only documents of the higher layers through the ordered source records | `src/multiagentg/infrastructure/plugins/manifiesto.py`, `registro.py`, `lifecycle.py`, `selection.py`; `src/multiagentg/infrastructure/managed_config.py`; `tests/multiagentg/test_plugin_selection.py`, `test_plugins.py`, `test_plugins_discovery.py`, `test_plugins_lifecycle.py`, `test_managed_config.py`; the eight release files of T1 | Auth or security, API contract, Cross-cutting configuration | R2, R3 (concatenation), R4 (grant parsing), R5 (server), R7 (grant, `remove`) | test-driven-development, work-unit-commits | pending | — |
| T3 | Decide the enabled state over the fixed inventory before any load, and show it, redacted, in the route, both CLI families and the TUI, with the unmatched warnings | `src/multiagentg/infrastructure/plugins/selection.py`, `registro.py`, `superficie.py`, `lifecycle.py`, `terminal.py`; `src/multiagentg/presentation/cli.py`, `tui.py`; `tests/multiagentg/test_plugin_selection.py`, `test_plugins.py`, `test_plugins_discovery.py`, `test_plugins_lifecycle.py`, `test_plugins_recarga.py`, `test_plugins_terminal.py`, `test_vendor_plugins.py`, `test_tui_plugins_terminal.py`; `docs/guides/plugins.md`, `managed-config.md`, `terminal-plugins.md`; the eight release files of T1 | Auth or security, API contract, Cross-cutting configuration | R3, R4 (matrix), R5, R6, R7 | test-driven-development, work-unit-commits | pending | — |
| T4 | Add the supervisor port and the reconciliation of trusted plans on the long-lived read path, driven only by a fake | `src/multiagentg/infrastructure/plugins/selection.py`, `recarga.py`, `superficie.py`; `src/multiagentg/infrastructure/agent_server/agent_server.py` (shutdown only); `tests/multiagentg/test_plugin_selection.py`, `test_plugins_recarga.py`, `test_vendor_plugins.py`, `test_agent_server_mount.py`; `docs/guides/plugins.md`; the eight release files of T1 | Auth or security, API contract, Cross-cutting configuration | R3 (global off), R4, R8 | test-driven-development, systematic-debugging, work-unit-commits | pending | — |
| T5 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1, T2, T3, T4. Each task, test first. T1 to T4 each increment the patch and synchronize all eight release surfaces plus `uv.lock` in their own runtime commit. Forecast: about 2100 written lines (T1 400, T2 600, T3 700, T4 400), above the indicative 400 because the layer, trust, output and transition matrices are substantial.

## Tests to write first

**T1** (`test_plugin_selection.py`, then the terminal suites)

- One table for `is_plugin_id` and `parse_control`: 64/65-character ids, 65/66-character prefix wildcards, `a..b` and `a.` valid, every invalid form R1 lists, a non-string; the reason never contains the input.
- `matches`: `team` against `team`, `team.x`, `team.`, `teamwork`; `team.*`; `*`.
- `select`: default with no match, last match wins, `["-*", "team.x"]`, repeated entries, the deciding object is the original one, a generator is consumed once per call and one candidate does not affect another.
- `Control` and `SelectionDecision` are frozen and slotted, with the exact fields.
- Terminal: the current suite stays as it is; new cases for values with surrounding blanks (now refused), first mention by wildcard, negative first mention, `{ name = "x", options = {} }` after nonempty options and an unmentioned discovery.

**T2**

- A state file without `control` is read as today, declaration by declaration.
- `control` accepts an array of strings only; tables, nested arrays, numbers and a scalar fail the whole manifest before any load (the fake loader records no call).
- Project and system documents: `control` alone is accepted; each other root key is refused; a missing document contributes nothing; an unreadable, non-UTF-8 or malformed system document raises `ManagedConfigError` and no lower layer takes its place.
- The arrays concatenate in state → project → system → managed order, each control with its layer as origin.
- `options`: every accepted type nested; datetime, date, time, NaN, both infinities and a non-table refused with the dotted key and the type, never the value; defaults independent per declaration.
- `runtime`: `"javascript"` or absent; every other type and spelling refused.
- A state file with `control` before the first `[[plugins]]` gives both the declarations and the controls.
- A declaration, source, hooks, options or runtime in a non-state document is refused; no source is loaded and no control applied after a schema failure, a failed substitution or an unresolved secret, and the reason carries no value.
- The managed document: the same refusals as the other higher layers, and no MDM probe outside macOS (blocked by question 1).
- The server-side grammar table of R1: dotted ids accepted, names with surrounding blanks refused.
- `PluginDeclarado` with three positional arguments still works.
- `mag plugin remove` keeps `control`, comments and siblings byte for byte; `add` writes name and source only.

**T3**

- The matrix of R4 with the fake loader: a disabled candidate is not loaded, takes no cap slot and stays listed; a re-enabled one returns to its own position; cap 1 with an early disabled candidate, an early enabled one and a failed load.
- No non-state document adds a source, a hook, an option or a grant.
- Warnings: exact text with and without inventory, duplicates in one layer and across layers, order after the reload notices, none for a matched candidate the cap or the loader refuses.
- `MAG_PLUGINS=0` in the selection, the route and the terminal: the reads of every document and folder are replaced by a function that fails.
- `MAG_PLUGINS=0` in `mag plugin list`, `add` and `remove`: spec 018's disabled behaviour stays, rows and file changes included.
- The complete hook and transform order with cap 1, and again after a re-enable.
- Removal and re-add: a discovery that remains and no candidate left, exact and wildcard controls, warning counts and order, re-add by hand and by the CLI, no source evaluated by the mutation.
- Status objects: every field of R7 with each origin, layer and winner; existing fields unchanged; a disabled plugin has `version=""` and `hooks=[]`.
- `redacted_options`: nested tables and arrays, one-character credentials, known token shapes, ordinary values unchanged; the same sentinel absent from the route, both CLI families and the TUI.
- A control or option with `\n`, `\t` and ESC adds no line and no field to any output.
- The TUI shows the refusals of the terminal family after its plugins.

**T4** (an async fake of the port that records its calls; no JavaScript, no child process)

- The ordered calls for: first start, unchanged reread, disable, re-enable, source change, options change, grant added and removed, declaration replaced by a discovery, removal, `MAG_PLUGINS=0`, shutdown.
- A change together with a disable gives one cleanup only.
- A failing `start`, `restart` or `cleanup` is reported once, is not retried by the next read and does not stop its siblings.
- `supervisor=None` makes no call and no status says that something runs.
- No `mag plugin` command receives a supervisor.

## Acceptance criteria

**T1**

- `domain/plugin_selection.py` exposes exactly the names of R1, does no I/O and imports nothing above the domain.
- `terminal.py` has no regular expression and no matcher of its own; `reclamados` and `ids_declarados` use the shared one.
- `mag plugins-terminal list` prints the same as before for every manifest that was valid without blanks.

**T2**

- Only the state document can declare a plugin, a hook, an option or a grant.
- Every refusal happens before a source is loaded or a control is applied, and carries no value.
- `infrastructure/plugins/managed_config.py` does not exist.

**T3**

- Selection runs after spec 024's precedence and deduplication and before any load and the cap.
- The inventory order never depends on a control.
- `origin` keeps its meaning; `deciding_control` and `control_origin` are null together.
- No secret of an option and no control character of a document reaches any output.

**T4**

- Only the long-lived route path reconciles; the last requested plan lives in the memory of the process.
- Each transition gives exactly the calls of R4, in inventory order, and shutdown cleans each outstanding name once, in activation order.
- No `runtime.py`, no JavaScript and no child process exist after this revision.

## Exploration

- `plugins/terminal.py`: `_ID`, `_COMODIN`, `TODOS`, `_nombrable` and `_coincide` are the grammar and the matcher to extract; `_entrada_de_texto` and `_entrada_de_tabla` strip their input today, which R1 ends.
- `plugins/manifiesto.py`: `_NOMBRE` is `[a-z0-9_-]{1,32}` and `validar_nombre` strips. `registro._descubierto` and `registro._elegido` use the same function for discovered names, so its change reaches discovery too.
- `plugins/registro.py`: `candidatos` returns the ordered inventory, refused candidates included (invalid name, link that leaves, alias, second name in one root); `cargar_declarados` applies the cap and loads. Selection goes between both.
- `plugins/registro.py` `validar_documento` refuses every root key but `plugins`; `lifecycle.leer_manifiesto` validates with it, so both readers accept `control` from one change.
- `plugins/lifecycle.py` turns `Resultado.avisos` into a dict by name in `listar` and `actualizar`: a warning keyed by the text of a control would replace the reload notice of the plugin with that name, and repeated warnings would collapse.
- `plugins/superficie.py`: `estado_de_plugins` is synchronous, holds a thread lock and runs in a worker thread, while the port is asynchronous.
- `infrastructure/managed_config.py`: `Source`, `read_source` and `current_system_directory` exist; the managed layer (macOS plist) does not: it is revision r2 of spec 023, which is not opened.
- `agent_server/mag_api.py` is where the ordered sources of `prefs` and `agents` are built from `read_source`; it is the shape to follow for `control`.
- Spec 030 appends `parts`, and in some rows `terminal_only` and `id`, after `origin` in `mag plugin list`: the fields of R7 go after them.
- `presentation/tui.py` `_ver_plugins` paints `resolver().plugins` and drops `rechazados`.
- `descubrimiento.legible` escapes what cannot be printed; every new field that carries text of a document goes through it (spec 024 audit, A024-02).

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_plugin_selection.py tests/multiagentg/test_plugin_entries.py tests/multiagentg/test_plugins.py tests/multiagentg/test_plugins_discovery.py tests/multiagentg/test_plugins_lifecycle.py tests/multiagentg/test_plugins_recarga.py tests/multiagentg/test_plugins_terminal.py tests/multiagentg/test_managed_config.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_vendor_plugins.py tests/multiagentg/test_tui_plugins_terminal.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | layer documents, runtime grant, options, supervisor port | Touched tests; prove that no higher layer grants a source, a hook or a runtime, that nothing loads after a refusal, and that no option secret is printed |
| API contract | `/api/plugins`, `mag plugin`, `mag plugins-terminal`, `PluginDeclarado`, `PluginTerminal` | Existing fields and constructors asserted unchanged; only the fields of R7 are added |
| Dependencies | `pyproject.toml`, `uv.lock` (version only) | `uv lock --check` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | product version sources, system documents | Version-consistency tests, `test_managed_config.py` and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite. CI is the suite of record. New and modified tests run with 0 skips.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Grammar table, matcher, last match, value-free reasons, both families |
| R2 | Root keys per document, array types, missing/unreadable/malformed layers, byte-identical state read |
| R3 | Concatenation order, re-enable across layers, `MAG_PLUGINS=0`, nothing created by a higher layer |
| R4 | Candidate matrix, grant literal, ordered supervisor calls, failure isolation |
| R5 | Option types and refusals, retention across transitions, terminal options |
| R6 | Exact warnings, duplicates, cap and order, terminal and TUI refusals |
| R7 | Status fields per origin and layer, redaction in every output, removal and re-add |
| R8 | One matcher, guides, version/lock, 0 skips |

## Open problems folded in

None related: P-124 is the aggregate parity tracker and remains open. The entries of the files each task touches are checked again when the revision opens.

## Spec problems

Questions the spec leaves open. None is decided here; each one names the task it blocks.

1. **Managed layer (T2).** R2 and R3 need the macOS managed document of spec 023, which is its revision r2 and is not opened. Does 033 wait for it, or does r1 ship state, project and system and leave the managed layer to a later revision?
2. **Existing names the new grammar refuses (T2).** Today `[a-z0-9_-]{1,32}` accepts `_x` and `-x`, and blanks around a name are stripped. Under R1 those declarations fail, and with them the whole manifest, while R2 promises that a state file without `control` behaves the same. Which rule wins, and is there a notice?
3. **Discovered names (T2).** R1 gives the new grammar to declarations and to the terminal family and does not mention discovery. If discovery takes it too, a folder `fake.ts` and a file `foo.d.ts` (id `foo.d`), refused today, become plugins. If it does not, a dotted plugin can only be declared.
4. **A broken project document (T2).** Only system and managed failures are defined. When `<cwd>/.mag/plugins.toml` is invalid, is the whole read refused, or only that layer ignored? A repository could use the first to switch off the user's plugins, and the second would drop a `-id` of the project in silence.
5. **`.jsonc` twins (T2).** Spec 023's readers also accept `.jsonc`. R2 names only `plugins.toml`. Are `plugins.jsonc` documents read in the project and system layers?
6. **What counts as inventory (T3).** Candidates that are refused before loading (an invalid name, a link that leaves its folder, an alias, the second plugin of one name in one root) are listed today. Can a control match them, do they appear in the `inventario:` text (a repeated name twice), and what is their `enabled`?
7. **Selection data of a refused candidate (T3).** R6 keeps the selection metadata of a candidate the cap refuses, and R7 forbids moving a failure between collections. In `/api/plugins` that candidate is only `{name, motivo}` in `rechazados`. Do those objects gain the new fields?
8. **NAME-selected reads (T3).** With `check NAME` or `update NAME` the read holds one candidate, so every control about another plugin would be unmatched. Are warnings computed over the whole inventory, or not given in a selected read?
9. **`check` and `update` of a disabled plugin (T3).** Neither the line nor the exit code is defined. Both commands exit 0 only when every selected plugin loads, and a disabled one is not loaded.
10. **Format of the CLI fields (T3).** "The same field labels/values" does not say how null, `true` and an options table are written, whether `origin` is repeated, or what the existing state field says of a disabled plugin.
11. **Where the calls are awaited (T4).** The read is synchronous, in a worker thread and under a thread lock; the port is asynchronous. The spec does not say who awaits, how two simultaneous reads are ordered, or which shutdown hook of the server cleans up.
12. **Where a supervisor failure is reported (T4).** "Reported once with a bounded redacted reason" names neither the collection (`avisos`, `rechazados` or a field) nor the bound, nor what the reads after the first one say.
13. **Direct files as declared sources (T4).** `RuntimePlan.source` may be a direct file, but after spec 030 a declaration whose source is a file is still refused, because the loader takes folders only. Which spec admits it: 033 or 031?
14. **References to review items.** The requirements cite B-3, B-4, B-5, B-7, B-8 and B-9, which are items of `review-r1.md` and not of the spec. The text was read as: B-3 the inventory of R3, B-4 the port of R4, B-5 the model of R4, B-7 the warnings of R6, B-8 the redaction and B-9 the removal of R7.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · r1 tasks drafted on the branch of spec 030, pending the integrated base. Nothing of this spec is developed.

## Answers to the spec problems (2026-12-27)

All fourteen are answered; the text is in "Amendments" of `spec.md`. 1: state, project and system
only. 2: refuse no name that works today. 3: discovery unchanged. 4: drop the project layer and
warn. 5: read `.jsonc`. 6: match loadable candidates. 7: `rechazados` unchanged. 8: whole
inventory. 9: disabled is not a failure. 10: existing output conventions. 11: one read at a time.
12: `avisos`, 200 characters, once. 13: direct files refused. 14: reading confirmed. No version
bump and no release files on the branch; they come with the pull request.
