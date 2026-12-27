# Runtime settings: the six knobs of the polish set

The product's behaviour in six places used to be decided by the code that
happened to run: the theme and the keybinds were already configuration, and the
`shell`, the update policy, the caps of a tool's output and how long an idle
shell stayed loaded were not. Each of the six is now a section of the
configuration the product already reads — `prefs.toml` of the state folder and
the project's `.mag/prefs.toml` layer (P-120) —, so all six are written,
validated and read the same way, with the same defaults, the same project layer
and the same reasons.

Nothing here is a second configuration store, a second reader or an environment
variable. A knob keeps one meaning in the two layers, a project cannot declare a
key the product does not have, and a value that carries a credential is refused
with the same rule every other key follows (it belongs to the protected store of
secrets, never to a file that travels with the repository).

| Knob | Default | What it decides |
|---|---|---|
| `appearance.theme` | `dark` | Light or dark, or following the system (`auto`). |
| `shortcuts` | `ctrl+k`, `ctrl+shift+l` | The keybind map. |
| `terminal.shell` | *(empty)* | The shell the agent's terminal runs its commands in. |
| `updates.mode` | `notify` | Whether the product looks for a new version. |
| `watcher.ignore` | *(empty)* | The globs a file walker skips. |
| `tool_output.max_lines` / `max_bytes` | `0` / `0` | The caps a tool's output must respect. |
| `idle.unload_after` | `0` | How long an idle shell stays loaded. |

Every default is today's behaviour: a machine that writes nothing changes
nothing. The knobs that are zero or empty are not "off by accident" — they are
the value that does nothing, which is the only honest default for a knob that
bounds something.

## Where they live

The state folder is where `mag doctor` says `prefs.toml` is, and it governs every
conversation on this machine:

```toml
[terminal]
shell = "pwsh"

[updates]
mode = "notify"

[watcher]
ignore = [".git/", "node_modules/", "dist/**"]

[tool_output]
max_lines = 2000
max_bytes = 262144

[idle]
unload_after = 900
```

A project declares its own layer in `.mag/prefs.toml`, next to its working tree.
What the project declares wins for the keys it names, except that it lowers the
caps of `tool_output` and does not raise them, and does not set `terminal.shell`
([managed-config.md](managed-config.md#a-project-only-adds-limits)); everything it
does not name keeps the value of the state folder:

```toml
[tool_output]
max_lines = 500
```

A value that does not fit is refused with its reason —`updates.mode debe ser
notify, disable`—, and a hand-edited file with a value that cannot be read leaves
the defaults in force and says so in the log, because a value that cannot be read
is not a reason to stop working.

The screen of Preferences edits the sections it has always edited (appearance,
shortcuts, general, notifications); these knobs are written in the file or
through `PUT /api/prefs`, the same door the screen uses, and a client that wants
to show them reads them from `GET /api/prefs` like it reads the rest.

## Themes and keybinds

Both were already configuration and stay where they were. `appearance.theme` is
`dark`, `light` or `auto`, and `auto` follows the system. The theme *catalog* is
`GET /api/themes`: the built-in names, the JSON files of `<state>/themes/` and
the ones a registered project keeps in `.mag-themes/`, each with the variables it
sets. Choosing a theme there applies its variables in the interface; the one that
survives a restart is the one `appearance.theme` names.

The keybind map is the `shortcuts` section, and the interface reads it from the
same place it writes it: `vendor/agent-canvas/src/routes/mag-shortcuts.ts` takes
the map from `/api/prefs` and binds `command_menu` and `toggle_theme` with it,
and the Shortcuts section of Preferences edits those same keys. The map is not
written into the interface:

- the actions are declared once, in `mag_api.ACCIONES_TECLA`, so a consumer can
  walk the map without knowing which names this revision happened to write —the
  terminal interface (B-31) is that consumer, and it does not need to be edited
  here for the map to be available to it;
- a keybind is modifiers plus one key (`ctrl+k`, `ctrl+shift+l`, `alt+f1`), with
  at most one of each modifier and no bare key: a bare key would fire on every
  press of that key while typing, and the product refuses it with its reason.

## The `shell` of the terminal

`terminal.shell` is the executable the agent's terminal runs its commands in —a
name resolved in `PATH` or a path. It is the same knob the mount already needed
on Windows: the vendored terminal chooses its shell by probing several candidates
with a timeout each, and with a loaded machine the probe runs out and the
conversation fails with "PowerShell is not available on this system" (P-104).

An empty value means "the mount decides", which is exactly what it did before:
`pwsh` on Windows, the vendored choice everywhere else. With a value, the
terminal is created with that shell and the probe never runs:

```toml
[terminal]
shell = "C:/Program Files/PowerShell/7/pwsh.exe"
```

It is read on every tool resolution, so a shell changed in a running server
applies to the next command —the same freshness the execution gate has for every
other knob. It is the user's or the administrator's: a project does not set it,
because the program it names would run with the first command allowed and the gate
judges the command, not what reads it.

## The update policy

`updates.mode` decides whether the product looks for a new version at all:

- `notify` (the default) is the check the interface asks for when you open
  Preferences: `GET /api/actualizaciones` answers the local version, the remote
  one, whether there is a new one and the state of the check itself;
- `disable` never goes to the network and answers `estado: "desactivado"` with
  the reason, so a screen that shows updates has something true to say.

No mode installs anything. The product has no self-updater: installing a version
is the installer's job, so the policy decides whether it *looks*. The policy is
read from the state layer and not from a project's —whether this machine looks
for a new version is not something a repository decides.

## The watcher's globs

The product has no file watcher of its own: what reads the tree is the file
listing tools and the repository map, both of which walk a working directory.
`watcher.ignore` is the list of globs those walkers skip, so a directory that
only holds build output or dependencies stops being read over and over.

A pattern names a file (`*.lock`), a directory (`build/`, `node_modules/`) or a
path fragment (`dist/**`), and it is matched against the path relative to the
working directory; a directory covers everything inside it, at any depth.

An empty list skips nothing, which is today's behaviour. **Where it is consumed:**
this revision publishes the list and its matching rule, and the point that applies
it is the file list of the repository map —`infrastructure/repomap/files.py` feeds
`application/repomap/repomap.py:find_src_files`, the walker that builds the ranked
file list— together with the vendored file listing tools. Wiring it there is a
revision of its own: the surface here does not reach those modules, and the list
is available with its rule so that wiring is one call (`runtime_settings.leer_ignore_del_observador(cwd).cubre(relativa)`).

## The caps of a tool's output

`tool_output.max_lines` and `tool_output.max_bytes` bound the text a tool leaves
the model with. The text of an observation is where every observation's text comes
from, so capping it bounds what is sent even for a tool that renders its own
fields afterwards; what a tool appends after that text —an exit code, a working
directory, a Python interpreter— is metadata, not output, and is not counted.

The cut is by whole lines first and by bytes second, never inside a character,
and the text says it was cut, with the cap and where it is configured. Images are
not text: they travel untouched here, because the caps of `media.image` are the
ones that govern pixels.

Zero means no cap, which is today's behaviour. The hook that applies the caps is
installed at mount time only when a cap is configured: a wrapper around a tool's
executor is invisible to the `isinstance` check the vendored `glob` tool makes on
its own executor to decide whether it may run in parallel, and a knob nobody set
must not cost anyone that parallelism. With a cap set, that cost is accepted; the
cap applies to the next server start.

## The idle unload

A conversation's terminal holds a shell process for as long as the conversation
lives. `idle.unload_after` is how long, in seconds, that shell may sit unused
before it is closed and the next command starts a fresh one. The state the shell
carried —its working directory, its variables— goes with it: that is what
unloading means, and the vendored executor rebuilds a closed session on its own.

Zero never unloads, which is today's behaviour. A conversation's tools are
resolved when it starts, so a conversation opened after the change carries it;
from there the decision is taken per command, under a lock, so two commands
arriving together cannot both close and both restart. A shell that refuses to
close is logged and the command runs anyway.

## Where each one is

| Concern | Code |
|---|---|
| What a value means, when it applies, what a text becomes | `src/multiagentg/domain/settings.py` |
| The defaults and the validation of every section | `PREFS_DEFECTO` and `_validar_prefs` in `src/multiagentg/infrastructure/agent_server/mag_api.py` |
| The project layer and the merged reading | `mag_api.leer_prefs` (P-120) |
| The readers the runtime uses | `src/multiagentg/infrastructure/agent_server/runtime_settings.py` |
| The shell and the idle unload, where the terminal is created | `herramientas._fijar_shell_de_la_terminal` and `_descargar_terminal_inactiva` |
| The caps of `tool_output`, installed at mount | `runtime_settings.instalar_topes_de_salida` |
| The update policy | `GET /api/actualizaciones` in `mag_api.py` |
| The keybind map, declared for its consumers | `mag_api.ACCIONES_TECLA` and `MODIFICADORES_TECLA` |

No vendored file is edited: both hooks are installed by the product at mount
time, on the points the vendored tree already exposes (`resolve_tool`, the single
point where the agent turns each tool of its list into a tool with an executor).

## Tests

| File | What it proves |
|---|---|
| `tests/multiagentg/test_ajustes_dominio.py` | Each model: defaults, a malformed value with its reason, when a cap cuts text, when an idle shell is unloaded, which globs are covered |
| `tests/multiagentg/test_ajustes_config.py` | The configuration side: defaults, patch, validation, project layer, the readers, and the update policy that never touches the network |
| `tests/multiagentg/test_ajustes_aplicados.py` | The shell, the unload and the caps applied on `resolve_tool`, with false tools and a false clock |
| `tests/multiagentg/test_vendor_ajustes_runtime.py` | The whole mount in a separate process, with the vendored tree: the terminal is created with the user's shell and not the project's, nothing is wrapped while a knob is zero, and the caps install when one is set |