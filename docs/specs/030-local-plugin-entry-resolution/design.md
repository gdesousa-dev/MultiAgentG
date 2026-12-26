# Design · Spec 030 · Local plugin entry resolution

- **Patterns:** none; the implementation adds a pure manifest/path resolver ahead of the existing plugin model.

## The problem

K-4 discovers directories but K-3 defines how local package parts are found. The SDK loader does not know this package.json contract. Resolution must be exact, contained and side-effect free so K-9 receives one normalized part map rather than duplicating path logic.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Entry model | `infrastructure/plugins/entries.py` | Immutable `PluginEntries`, package/part metadata, terminal-only status and containment validation. |
| Manifest resolver | `infrastructure/plugins/entries.py` | Read `package.json` under the cap below; resolve exports and root conventions without executing content. |
| Loaded model | `infrastructure/plugins/cargador.py` | Add optional entries to `PluginCargado` without changing existing SDK fields; keep `cargador.cargar` directory-only in r1. |
| Discovery/output/reload | `infrastructure/plugins/registro.py`, `infrastructure/plugins/recarga.py`, `infrastructure/plugins/lifecycle.py`, `presentation/cli.py` | Include direct files/entry metadata, stamp admitted direct files by path metadata for cache/reload, and display parts without execution claims. |
| Tests | `tests/multiagentg/test_plugin_entries.py`, `test_plugins_discovery.py`, `test_plugins_terminal.py` | Full manifest/root/target/direct-file matrices, old-constructor compatibility, inert reload and no-SDK/no-content-read checks. Zero skips, in these tests and in the CI run of the final head (spec 019 is merged). |
| Guide/release | `docs/guides/plugins.md`, eight version-bearing files | Document resolution and synchronize the next free version/lock. |

### Manifest reading

`package.json` is read as UTF-8 with a 65,536-byte cap, reading at most 65,537 bytes to detect overflow. A larger file, an I/O error, or invalid UTF-8 refuses only that candidate with a bounded diagnostic and does not select root conventions. At or under the cap, malformed JSON and valid non-object JSON follow the R1 no-manifest fallback. Tests cover 65,536 and 65,537 bytes, invalid UTF-8, read errors and the maximum number of bytes read.

### GUI entries

r1 detects no GUI entry and leaves `PluginEntries.gui` as `None`; `./gui-experimental` and `gui-experimental.*` files are ignored. Detection, identity and the field's final form belong to spec 036's redraft on the `plugin.toml` format (owner decision 21). A `plugin.toml` folder found by discovery today is listed like any other directory, with zero hooks and no parts.

`PluginEntries` is `@dataclass(frozen=True, slots=True)` with fields in this order: `package: Path`; `name: str | None = None`; `server: Path | None = None`; `tui: Path | None = None`; `gui: Path | None = None`; `rpc: Path | None = None`; `origin: Literal["manifest", "project-discovery", "global-discovery"] = "manifest"`; and `terminal_only: bool = False`. All non-None paths are absolute resolved paths; `package` is a directory for a package and a file for a direct entry. Targets are resolved and required to remain regular files under the resolved package root. Only relative string targets are accepted. URL/absolute/package-import/parent/escape forms and symlink escapes are refused before K-9 can see them.

For a local directory, an absent `package.json`, malformed JSON, or a valid non-object JSON value counts as no manifest and selects root conventions. The manifest branch predicate is exactly `typeof manifest?.name === "string" && manifest.exports !== undefined`. If it is false, root conventions are selected before either present field is validated: this includes missing/non-string `name` with any `exports`, and missing `exports` with any `name`. An empty string satisfies that predicate, but Host 2.4.5 then tests `target.name` for truthiness; preserve its local-path behavior for empty names and test it separately. When a nonempty name selects package-export resolution, `exports` must be a plain, non-array object and each recognized target value must be a string; invalid values reject the whole candidate with no root fallback. Other package fields do not affect resolution.

After the nonempty-name export branch is selected, server tries `./server` and then `.`. For server only, an absent key or a failure in Host 2.4.5's missing set (`ENOENT`, `ENOTDIR`, `MODULE_NOT_FOUND`, `ERR_MODULE_NOT_FOUND`, `ERR_PACKAGE_PATH_NOT_EXPORTED`, `ERR_UNSUPPORTED_DIR_IMPORT`) advances to the next candidate; if neither resolves, `server` is absent. TUI and RPC each try only `./tui` and `./rpc`, respectively, and are absent when that key or its resolution is missing. A present non-string target, unknown scheme, containment violation or non-missing resolution error rejects the whole candidate; it never falls back to another server key, root conventions, or a partial `PluginEntries`.

For root conventions, server tests `server` then `index`, while TUI/RPC use their own names. For root-convention `server`/`index`, `tui` and `rpc`, and for any other extensionless specifier handled by the pinned Node resolver, extension inference occurs only after the initial resolution misses and `path.extname(specifier)` is empty, in exact order `.ts`, `.tsx`, `.js`, `.jsx`, `.mts`, `.mjs`, `.cts`, `.cjs`. Direct-file discovery remains closed to `.ts` and `.js`.

For package-export resolution, server, TUI and RPC explicit string targets have no Host-level suffix allowlist: a target with an extension is resolved as written, while only an extensionless specifier uses the inference above. All targets remain subject to the r1 string-only, relative-path, scheme, regular-file and containment rules.

Direct discovery admits only immediate candidate files with a case-sensitive final `.ts` or `.js` suffix whose resolved target is a regular file contained by the resolved discovery root. A direct symlink escape is refused; wrong suffixes and non-regular entries are not discovered. For direct files, the containment root is the discovery root even though `PluginEntries.package` is the file itself. Package-directory export/root targets continue to use the resolved package root. Direct `.tsx` files are not discovered, and no direct file content is read. Within one discovery root, directory and direct-file candidates are ordered together by (provisional name, entry name) in code-point order; the first of two equal names wins and each later one is a refusal under that name, with no load or cap consumption.

Direct-file discovery uses an inert synthetic `PluginCargado`, not `cargador.cargar` or `Plugin.load`: `name` is the filename without its final `.ts`/`.js` suffix solely as the provisional registry/deduplication/list key, `version=""`, `path=str(resolved_file)`, `hooks=()`, and `entries=PluginEntries(package=resolved_file, server=resolved_file, origin=<candidate origin>, terminal_only=False)`. The provisional filename key is not the plugin id; list marks the stable id as pending and leaves that id to K-9's server definition. Invalid provisional names follow the existing declaration-name refusal. `cargador.cargar` remains directory-only in r1. `recarga.huella_de` returns one metadata stamp `(relative filename, mtime_ns, size)` for an admitted direct file, allowing the existing registry to cache/reload it without reading content or scanning it as a directory. Discovery/lifecycle/reload tests cover no SDK call, provisional-versus-stable identity, mtime/size changes, same-path last-good and zero hooks.

`name` is the `package.json` `name` when the package-export branch resolved the package, else `None`. TUI-only (`tui` set, no `server`) sets `terminal_only=True` for the terminal configuration path and is not auto-started as a server plugin.

Add `entries: PluginEntries | None = None` to `PluginCargado` after the existing `hooks` field, preserving all current positional and keyword construction. Tests instantiate the old four-positional-argument form, verify immutability/defaults, and assert origin and the complete part map. Existing vendored manifest/hook parsing remains unchanged. Discovery still creates zero-hook declarations; resolution does not turn JavaScript functions into authorized hooks. `mag plugin list` prints the resolved part names, `terminal_only` state and pending stable identity for direct files, not a loaded/executed claim. K-9 consumes the entries and connects explicitly authorized hooks/parts.

Resolution is part of the loader handed to `Registro.cargar`, so K-7's last-good rule covers a resolution refusal on reload, with its notice. `mag plugin list` is built by spec 018's `lifecycle.listar`.

## Design decisions

- `@opencode/plugin@2.4.5/dist/host.js` and `host.d.ts`, together with `@opencode/util@2.4.5/dist/runtime/import.node.js`, are normative for r1 resolution, consistent with ADR-0081 (runtime line moved to Node 26 LTS by the owner on 2026-12-26) and spec031 R14. The two live documentation pages are explanatory; when they differ, the pinned sources govern and the discrepancy is recorded in implementation notes. An API/runtime upgrade requires a new lock/runtime revision and fresh contract fixtures.
- No conditional/array exports or JavaScript execution is introduced in r1; unsupported forms fail explicitly.
- Package/root resolution performs no network, npm installation or Plugin.define evaluation.
- Existing SDK plugin formats and the zero-hook discovery guarantee remain compatible and covered by their current suites.
