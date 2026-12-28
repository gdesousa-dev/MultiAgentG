# Plugins: the local manifest and its lifecycle

`plugins.toml` is the manifest of the plugin system: it declares which local
plugins the turn may load, and which hooks of the turn each one exposes. It
lives in the state directory (the one `mag doctor` reports), next to
`prefs.toml`, `hooks.toml` and `agents.toml`, and the plugins themselves live in
the `plugins/` folder of that same directory.

```toml
# <state>/plugins.toml

[[plugins]]
name = "mi-plugin"          # a plugin id, see "Turning plugins on and off"
source = "mi-plugin"        # relative to <state>/plugins, or absolute (see below)

[plugins.hooks]             # only the four points of the turn
pre_tool = "allow"          # allow | deny | ask
post_tool = "ask"
```

A declaration is refused whole with its reason when it has an unknown field, a
hook point that is not one of the four of the turn, a mode that is not one of
the three, a repeated name, or a source that is not a local folder inside the
plugins folder. Nothing is corrected on the way in.

An absolute source may also be inside `.opencode/plugins/` of the project in
use, which is how a plugin of that project gets its hooks. From any other
project the same declaration is refused.

## Discovery: found is not authorized

A plugin does not need a declaration to be seen. These folders are discovered:

| Folder | `origin` |
|---|---|
| each folder and each `.ts` or `.js` file of `.opencode/plugins/` of the project | `project-discovery` |
| each folder and each `.ts` or `.js` file of the plugins folder (`<state>/plugins`, or `MAG_PLUGINS_CARPETA`) | `global-discovery` |

**Discovery never authorizes a hook.** A discovered plugin is read and listed as
a declaration with no hooks, so the gate refuses every hook its files declare.
Nothing of it is executed or imported, and only its manifest, its
`hooks/hooks.json` and its `package.json` are opened: not its skills, agents,
commands, `.mcp.json` or code.
To let a hook run, declare the plugin in
`plugins.toml`; that entry replaces the discovered one of the same name, and its
`origin` is `manifest`.

The project is the directory `mag plugin list`, `check` or `update` runs in, and
for `GET /api/plugins` the workspace of the live conversation. The route takes
no folder from its caller, and without a workspace it reads only the plugins
folder.

- Only the immediate children count, with that exact spelling and case. A
  `plugins/` folder next to the code, nested folders and files with any other
  suffix (`.tsx`, `.mjs`, `.TS`) are not discovered. The folder name is the
  plugin's name and follows the same rule, whatever name its manifest says.
- The name of a file is its name without the suffix. It is only the key it is
  listed by: its own id is inside the file, which nobody opens, so the list says
  `id=pending`.
- When a folder and a file of one place have the same name, the folder keeps it,
  then the `.js` file, then the `.ts` one, and each later one is a refusal.
- The order is `plugins.toml`, then the plugins folder, then the project, each
  of the last two by name. The first one to use a name keeps it (a project never
  replaces a plugin of the user; its same-named one is reported as ignored), and the cap of
  active plugins (`MAG_PLUGINS_PLUGINS_ACTIVOS`) applies in that order.
- One folder is loaded once. When two names lead to it, the first one keeps it
  and each later name is a refusal.
- A link is followed only while it stays inside the folder it was found in. A
  discovered plugin is refused, without being read, when it is a link that
  leaves or has one anywhere inside; so is a whole `.opencode/plugins/` that
  leaves its project. Declare a plugin that needs such a link inside it.
- A discovered plugin with more than 20,000 files and folders is refused.
- A folder or file `plugins_terminal.toml` names, on or off, is the terminal's and is
  not discovered. A declaration in `plugins.toml` still counts.

## The parts of a plugin

A plugin can have a server, a TUI and an RPC part, each one a file. Reading the
plugins finds which files those are and does not open or run them: `parts=` in
`mag plugin list` means "this file is there". No JavaScript runs in this version.

| The folder has | The parts come from |
|---|---|
| a `package.json` with a non-empty `name` and `exports` | `exports`: the server is `./server`, or `.` when that leads to no file; the TUI is `./tui`; the RPC is `./rpc` |
| anything else: no `package.json`, one that is not a JSON object, no `name` or no `exports` | the files of its root: the server is `server`, or else `index`; the TUI is `tui`; the RPC is `rpc` |

- A name without a suffix is looked for as it is and then with `.ts`, `.tsx`,
  `.js`, `.jsx`, `.mts`, `.mjs`, `.cts` and `.cjs`, in that order. A target with
  a suffix is taken as written. The spelling is exact on every platform.
- A folder is not a part. `server/` next to `server.ts` ends the search of
  `server`, and `index` is next.
- A direct file is the server of a plugin with no other part.
- A plugin with a TUI and no server is for the terminal only
  (`terminal_only=true`).
- GUI parts are not detected: `./gui-experimental` and `gui-experimental.*` are
  ignored.

These refuse the whole plugin, declared or discovered. It never falls back to the
next key or to the root files, and the reason names the key and not its text:

- a `package.json` of more than 65,536 bytes, not in UTF-8 or that cannot be read;
- a `package.json` nested more deeply than can be parsed, malformed or not;
- with a `name`, an `exports` that is not a table of paths. Conditions
  (`import`, `default`) and arrays are not supported, and a pattern (`./*`) is
  ignored like any other key;
- a target that is not a text starting with `./`, that has `..` or
  `node_modules`, or one of the characters `\ % ? # :`;
- a link that leaves the plugin's folder.

Where the parts are is resolved again on every read. A plugin that stops resolving
while the server runs keeps its last good hooks and version, with a notice, like any
other broken declaration, but not a part that is no longer a file inside the folder.

## Local sources only

A source is a path on this machine. The closed, case-sensitive list of remote
prefixes is refused before the path is resolved or anything could be fetched:

`github:`, `git@`, `git://`, `ssh://`, `git+ssh://`, `git+http://`,
`git+https://`, `http://`, `https://`, `file://`, `npm:`

A source is a folder. A direct file is discovered and cannot be declared, so it
has no way to get a hook in this version.

Everything else is read as a filesystem path, and a path still has to exist and
resolve inside one of the folders above: a bare package name is not a shorthand for a
download, it is a folder name that either is there or is not. A link that
points outside the folder is refused as an outside path, because the check
resolves it first.

## The commands

```
mag plugin add NAME PATH
mag plugin list [--builtin]
mag plugin check [NAME]
mag plugin update [NAME]
mag plugin remove NAME
```

| Command | What it does |
|---|---|
| `add` | Validates NAME and PATH and appends one `[[plugins]]`. PATH may be relative to the current directory, absolute, or start with `~`; what is stored is always the resolved folder relative to the plugins folder, in posix form. It refuses an already-declared NAME, a resolved source another declaration already uses, an outside path and a remote source. It creates no copy of the plugin. |
| `list` | Prints every declared and discovered plugin with its source, its declared hooks, its current load result and its `origin`, without running a hook. A plugin with parts adds `parts=` after them, `terminal_only=true` when it only has a TUI, and `id=pending` when it is a direct file, whose result is `encontrado, sin ejecutar`. `--builtin` adds the built-in inventory, which is explicitly empty because no built-in plugin registry exists. A valid manifest exits 0 even when a plugin fails to load; an unreadable or invalid manifest or configuration exits 1. |
| `check` | Inspects without saving anything. A source whose fingerprint matches the registry is reported unchanged without being read again; a changed or unknown one is trial-loaded and the answer is thrown away. A fresh CLI has no history, so it reports `baseline=unknown` instead of claiming changed or unchanged. Without NAME it covers the discovered plugins too. Exits 0 only when every selected plugin is load-valid. |
| `update` | The only command that mutates the registry of the process. It processes every selected plugin, discovered ones included, one by one (not as a transaction), and exits 0 only when all are accepted, an unchanged no-op included. |
| `remove` | Deletes only NAME's declaration. The plugin's folder and the other declarations are untouched, and an unknown NAME exits 1 with the manifest byte-identical (a missing manifest is not created to say it). |

All other command and flag combinations are usage errors: `--builtin` is valid
only on `list`, and argparse exits 2 for them. Domain failures exit 1.

## check, update and the registry lifetime

The server keeps a reload registry between reads, so a plugin that changes on
disk is followed on the next read of `GET /api/plugins` without a restart
(`docs/guides/terminal-plugins.md` covers the terminal family). A CLI run is a
process of its own: it has no server history, and it never contacts one.

- `check` receives a registry and never writes to it. With a warm one it can say
  `sin cambios` because the fingerprint matched; with a fresh one it says
  `baseline=unknown` and trial-loads.
- `update` is the only writer of that registry. A failed load keeps the last
  good object only when the same cached source path still exists, its
  fingerprint is nonempty and the loader raised `PluginNoCargable`; it is then
  reported as kept, and the command exits 1. A fresh registry, a changed source
  path or a folder that disappeared has no previous version to keep.
- A malformed manifest aborts before the registry is asked, so it never claims
  a last-good declaration.

A change is noticed by the date and size of the plugin's files. One behind a link
inside the plugin, or past its first 20,000 entries, is not.

What `list`, `check` and `update` print of a plugin's files is escaped, so a
version or a reason stays in its own field and carries no terminal sequence.

## Turning plugins on and off

A `control` array turns plugins on and off without touching their declaration.
Each entry is an id, `*` or a prefix wildcard (`team.*`, every id that starts
with `team.`), with one leading `-` to turn off. Nothing is trimmed: no spaces,
no uppercase. An id is 1 to 64 of `a-z 0-9 _ . -`, starting with a letter or a
digit. The last entry that matches a plugin decides it; a plugin nothing matches
is on.

| Layer, lowest first | Document | May hold |
|---|---|---|
| state | `<state>/plugins.toml` | `control` (before the first `[[plugins]]`) and `[[plugins]]` |
| project | `<project>/.mag/plugins.toml` or `.jsonc` | `control` only; it can only turn off the project's own plugins |
| system | `plugins.toml` or `.jsonc` in the system directory (`managed-config.md`) | `control` only |

```toml
control = ["-team.*", "team.status"]
```

The arrays are read one after another, so the system layer has the last word.
The project layer never turns on what the state layer turned off, and never turns off
a declared plugin or one of the plugins folder of the state (ADR-0089).
There is no macOS managed-preferences layer for plugins yet. An invalid project
document, or one over 64 KiB or 256 entries, is ignored with a warning; an invalid system document stops the read.

A plugin that is off is listed with `enabled=false` and is not loaded, so it
takes no place under the cap. No entry creates a plugin, a hook or a source. An
entry that matches no loadable plugin gets a warning:
`aviso: <entry> — ningún plugin del inventario se nombra así (inventario: ...)`.
Folders found by discovery keep the names of before (no dots), and an older
declared name such as `_x` is still accepted, although only `*` can name it.

A declaration may also carry `options`, a table of strings, booleans, integers,
finite numbers, arrays and tables, and `runtime = "javascript"`, a grant that is
recorded and shown and runs nothing yet. Turning a plugin off keeps both.
No output shows the value of an option: it shows the keys and the type of each
value (`<string>`, `<integer>`), and booleans as they are.

## The switch

`MAG_PLUGINS=0` (also `false`, `no`, `off`) turns the whole plugin system off.
It does not prevent `add` or `remove` from changing the file, and neither of
them loads a source. Nothing is discovered. `list` still prints the
declarations, marked `disabled by MAG_PLUGINS`, without loading them. `check` and `update` print the
same mark, leave the registry and the sources unchanged, and exit 1. No command
changes the switch.

## What no command does

- No source is copied, moved or deleted: the folder is the owner's, and the
  manifest only points at it.
- No remote traffic, no package manager, no credentials and no second manifest.
- No hook is executed by a lifecycle read. Running a hook stays where it always
  was: the turn, behind the execution gate.
- `plugins_terminal.toml` is not touched. That manifest is the terminal's own
  and is written by hand; see `docs/guides/terminal-plugins.md`.

## The terminal family

The plugin system has two manifests, and they answer different questions:
`plugins.toml` says what may run inside the turn (the hooks), and
`plugins_terminal.toml` says what the terminal mounts, in order, with options.
One plugin folder can carry both. The terminal manifest has no lifecycle
writer: `mag plugin add` and `mag plugin remove` change only `plugins.toml`.
