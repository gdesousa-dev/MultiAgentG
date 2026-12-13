# Spec 018 · Local plugin lifecycle CLI

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-05 (ADR-0078 autonomous approval after applying every review-r1 B/I finding)
- **Topic:** Add `mag plugin add/list/check/update/remove` over the existing local `plugins.toml` registry and reload path.
- **Ticket:** K-6 / owner local-lifecycle decision of 2026-12-05 / existing P-122 local-plugin boundary
- **Decisions:** Uses ADR-0078 and the existing local-source policy in `infrastructure/plugins/manifiesto.py` and `registro.py`. ADR-0022 governs remote public skills and is not a basis for this lifecycle.
- **Design:** `design.md` fixes local command semantics, atomic manifest writes, registry lifetime and no-op/error behavior.
- **Depends on:** `fix/sesion-reinicio-pc` merged first so plugin reload and CI fixes are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-05 | Local-only lifecycle commands, atomic registry writer and focused tests | `tasks-r1.md` | not opened |

## Why

Only `plugins-terminal list` and read-only plugin surfaces exist. The owner explicitly chose a local lifecycle rather than reopening npm/git plugins. The commands must manage the same `plugins.toml` that `cargar_declarados` reads, without another registry, package download or source deletion. A standalone CLI cannot share the server’s in-memory reload history, so baseline and last-good claims are limited to a caller-owned registry used within one process.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | The grammar is `mag plugin add NAME PATH`, `list [--builtin]`, `check [NAME]`, `update [NAME]` and `remove NAME`. All other command/flag combinations are usage errors; `--builtin` is valid only on `list`. Argparse errors exit 2 and domain failures follow the complete exit matrix in `design.md`. | Parser/usage and exit-code tests cover every form, missing/extra args, misplaced `--builtin` and each result class. |
| R2 | r1 | `add` validates NAME through the existing declaration rule and PATH as an existing directory whose resolved path lies inside the configured plugins folder. It atomically appends `[[plugins]]` with `name=NAME` and `source=resolved_path.relative_to(resolved_plugins_folder).as_posix()`. It creates no copy and refuses an already-declared NAME, a resolved source already used by another declaration, outside paths and remote sources without changing the manifest. | Filesystem tests cover relative/absolute inside paths, both duplicate forms (including two spellings of one source), outside/remote refusal and byte-identical manifest after failure. |
| R3 | r1 | `list` prints each valid declaration's name, source, declared hooks and current load/reload result without executing hooks. With `--builtin`, it also prints the built-in inventory explicitly as empty. A valid manifest with reported load failures exits 0 after printing all statuses; an unreadable/invalid manifest or configuration exits 1. With `MAG_PLUGINS=0`, it prints declarations marked `disabled by MAG_PLUGINS` without loading sources. | Output/exit tests cover populated/empty registries, load failures, `--builtin`, disabled mode, invalid manifest and no hook execution. |
| R4 | r1 | `check` uses a non-mutating registry inspection operation: matching fingerprints report unchanged without reloading; changed or unknown sources get a trial load without saving/removing registry entries. It accepts a caller-owned `Registro`; a fresh standalone CLI registry reports `baseline=unknown`, not changed or unchanged. It exits 0 only when every selected declaration is load-valid, otherwise 1. | Tests assert cached object identity/fingerprints and running versions are unchanged after success or failure, plus baseline-unknown output and invalid-source exits. |
| R5 | r1 | `cargar_declarados` gains an optional NAME selector: it validates the manifest, refuses unknown NAME before any load and loads only the match, skipping the undeclared-directory sweep for selected reads. `update` alone mutates the supplied `Registro`; selected siblings are never loaded or evicted. Multi-item updates are per-plugin, not transactional. | Tests assert selected loader call counts, sibling cache identity and multi-item partial results, with no selector preserving current all-declaration behavior. |
| R6 | r1 | Registry lifetime is explicit: a fresh CLI has no baseline and a failed first load reports `no previous version`. Last-good applies only when the selected declaration resolves to the same already-cached source directory, it still exists with nonempty fingerprint and `cargador.cargar` raises `PluginNoCargable`; then the previous object is reported with failure and exit 1. Changed source/fresh registry has no previous version; a missing directory follows existing drop behavior; malformed TOML aborts before registry loading with no last-good claim. | Tests cover a warm lifecycle API registry, fresh CLI, same-path load failure, changed path, missing directory and malformed manifest independently. |
| R7 | r1 | `remove` atomically deletes only NAME's `[[plugins]]` declaration and leaves its source and siblings untouched. Unknown NAME returns 1 with a byte-identical manifest. `MAG_PLUGINS=0` does not prevent `add` or `remove` from changing the file, and neither loads sources. | Tests prove source/sibling preservation, unknown refusal, disabled-mode writes and subsequent loader removal without a source load. |
| R8 | r1 | Add/remove first read the original manifest strictly. Only `FileNotFoundError` means absent: `add` may start an empty TOML document; `remove` returns unknown NAME without creating a file. Every other `OSError`, decode, TOML parse or declaration error aborts with exit 1 and a byte-identical original. Updates use an atomic same-directory temporary-file replace, preserving sibling entries/comments and cleaning only the temporary file after failure. | Fault-injection tests cover missing file, read permission/error, invalid UTF-8/TOML, serialization/write/replace failure, cleanup and comment preservation. `leer_manifiesto`'s empty tuple is never used as proof of absence. |
| R9 | r1 | The closed case-sensitive remote-prefix matrix is `github:`, `git@`, `git://`, `ssh://`, `git+ssh://`, `git+http://`, `git+https://`, `http://`, `https://`, `file://`, `npm:`. `es_fuente_local` shares exactly that refusal with add and rejects before path resolution or network-capable calls. A bare package name is only a filesystem PATH and must independently satisfy existence/containment. No SDK or remote channel is added; runtime/version sources change together. | Parameterize every prefix and assert resolver/network fakes are never called; bare-name containment, existing plugin suites and version/lock checks pass. |
| R10 | r1 | Add `docs/guides/plugins.md`, update `docs/guides/terminal-plugins.md` and both `plugins-terminal` CLI descriptions. They state that `plugins_terminal.toml` remains handwritten, while `plugins.toml` may be handwritten or changed with `mag plugin add/remove`, and cross-link both guides. | Documentation checks find the new command and corrected statements, with no claim that the terminal manifest has a lifecycle writer. |

## Problems this spec closes

None directly: P-124 remains the aggregate parity tracker. `PROBLEMS.md`, the P-122 local-source boundary and the current registry/reload implementation were checked on 2026-12-05.

## Out of scope

- Remote npm/git installation, version ranges, registry update channels or credentials.
- Source copying, source deletion, `.opencode` discovery (K-4) and plugin storage/migration (K-10).
- Invented built-in plugin ids, hook execution during lifecycle reads, server-registry IPC or a second manifest.

## Final validation

Pending.
