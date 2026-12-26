# Design · Spec 018 · Local plugin lifecycle CLI

- **Patterns:** none; the implementation adds a thin writer around the existing declaration and reload modules.

## The problem

`registro.leer_manifiesto` validates and reads `[[plugins]]`, but no production writer exists. The loader only admits directories inside the configured plugins folder. `cargar_declarados` loads every declaration, `Registro.cargar` mutates changed entries and a fresh CLI process has no reload baseline. The implementation must make those boundaries explicit rather than inventing history or server IPC.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| CLI | `presentation/cli.py` | Add the `plugin` parser family, output and the complete exit matrix; update both `plugins-terminal` descriptions. |
| Lifecycle writer | `infrastructure/plugins/lifecycle.py` | Strict original reads, path validation, atomic manifest replace and command orchestration. |
| Registry reader | `infrastructure/plugins/registro.py` | Add optional NAME selection without loading siblings or running the undeclared-directory sweep for selected reads. |
| Reload inspection | `infrastructure/plugins/recarga.py` | Add non-mutating fingerprint/trial-load inspection; only update mutates the caller-owned registry. |
| Source policy | `infrastructure/plugins/manifiesto.py` | Share the closed remote-prefix refusal between add and loader. |
| Lifecycle tests | `tests/multiagentg/test_plugins_lifecycle.py` | Registry lifetime, selected loads, strict reads, source policy and fault injection. |
| CLI tests | `tests/multiagentg/test_plugins_terminal.py` | Command grammar, output and exit behavior without hook execution. |
| Guides | `docs/guides/plugins.md`, `docs/guides/terminal-plugins.md` | Document local lifecycle, corrected handwritten-manifest distinction and cross-links. |
| Release | Eight existing version-bearing files | Synchronize `pyproject.toml`, `uv.lock`, installer, three desktop files, issue template and release fixture. |

For add, expand `~` and resolve a relative PATH against the invocation cwd. Resolve the configured plugins folder separately, require an existing contained directory, and always store `resolved_path.relative_to(resolved_plugins_folder).as_posix()`. Never store input text unchanged. Duplicate NAME and duplicate resolved source are separate refusals.

For add/remove, strictly read the original before creating a temporary file. Only `FileNotFoundError` means absent. Parse and modify that `tomlkit` document to preserve siblings and comments; `leer_manifiesto` may validate but its empty tuple is not an existence proof. Serialize, flush and close a same-directory temporary file, then `os.replace`; every failure removes only the temporary file and leaves the original byte-identical.

`check` compares fingerprints without mutation. A match reports unchanged without reloading; a changed or unknown source gets a trial load without saving/removing entries. `update` alone calls the mutating registry load. `cargar_declarados(name=...)` validates the whole manifest, refuses unknown NAME before any load, loads only the match and skips the undeclared-directory sweep for selected reads.

A fresh CLI creates a fresh registry and never contacts a running server. It reports `baseline=unknown`; a failed first load reports `no previous version`. Last-good applies only to a still-existing, same-path cached source with nonempty fingerprint whose loader raises `PluginNoCargable`. Changed path/fresh registry has no previous version, missing directory follows existing drop behavior, and malformed TOML aborts before registry loading with no last-good claim.

## Exit and disabled matrix

- Usage errors exit 2 through argparse. Successful add/remove exit 0; their validation, unknown-NAME, read, serialization, write and replace failures exit 1.
- `list` exits 0 after a valid manifest and all statuses are printed, including failures and last-good warnings; unreadable/invalid manifest/configuration exits 1.
- `check` exits 0 when every selected declaration is load-valid, changed or unchanged, and exits 1 for unknown NAME or any invalid declaration/source.
- `update` exits 0 only when every selected declaration is accepted, including unchanged no-ops, otherwise 1 after processing all selected declarations.
- Multi-item check/update is per-plugin, not transactional: successful siblings may be reported/reloaded and every failure is printed without traceback.
- `MAG_PLUGINS=0` does not prevent add/remove from changing the file and neither loads sources. `list` prints valid declarations marked `disabled by MAG_PLUGINS` without loading or hook execution. `check` and `update` print disabled, leave registry/sources unchanged and exit 1. No command changes the switch.

## Design decisions

- No source directory is copied or deleted by any command.
- Builtins are reported as an explicitly empty inventory because no built-in plugin registry exists; the execution gate is not relabelled as one.
- Lifecycle reads never execute hooks. Only the existing verification path determines admitted hook definitions.
- The closed case-sensitive remote-prefix matrix is `github:`, `git@`, `git://`, `ssh://`, `git+ssh://`, `git+http://`, `git+https://`, `http://`, `https://`, `file://`, `npm:`. A bare package name is only a filesystem PATH and must independently satisfy existence/containment.
- `docs/guides/terminal-plugins.md` and both CLI descriptions say: “The terminal list writes nothing: `plugins_terminal.toml` is written by hand. The separate `plugins.toml` manifest may be written by hand or changed with `mag plugin add` and `mag plugin remove`; see `docs/guides/plugins.md`.”
