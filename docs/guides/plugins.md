# Plugins: the local manifest and its lifecycle

`plugins.toml` is the manifest of the plugin system: it declares which local
plugins the turn may load, and which hooks of the turn each one exposes. It
lives in the state directory (the one `mag doctor` reports), next to
`prefs.toml`, `hooks.toml` and `agents.toml`, and the plugins themselves live in
the `plugins/` folder of that same directory.

```toml
# <state>/plugins.toml

[[plugins]]
name = "mi-plugin"          # a-z, 0-9, _ and -, at most 32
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
| each folder of `.opencode/plugins/` of the project | `project-discovery` |
| each folder of the plugins folder (`<state>/plugins`, or `MAG_PLUGINS_CARPETA`) | `global-discovery` |

**Discovery never authorizes a hook.** A discovered plugin is read and listed as
a declaration with no hooks, so the gate refuses every hook its files declare.
Nothing of it is executed or imported, and only its manifest and its
`hooks/hooks.json` are opened: not its skills, agents, commands or `.mcp.json`.
To let a hook run, declare the plugin in
`plugins.toml`; that entry replaces the discovered one of the same name, and its
`origin` is `manifest`.

The project is the directory `mag plugin list`, `check` or `update` runs in, and
for `GET /api/plugins` the workspace of the live conversation. The route takes
no folder from its caller, and without a workspace it reads only the plugins
folder.

- Only the immediate folders count, with that exact spelling and case. A
  `plugins/` folder next to the code, nested folders and loose files are not
  discovered. The folder name is the plugin's name and follows the same rule,
  whatever name its manifest says.
- The order is `plugins.toml`, then the project, then the plugins folder, each
  of the last two by name. The first one to use a name keeps it, and the cap of
  active plugins (`MAG_PLUGINS_PLUGINS_ACTIVOS`) applies in that order.
- One folder is loaded once. When two names lead to it, the first one keeps it
  and each later name is a refusal.
- A link is followed only while it stays inside the folder it was found in. A
  discovered plugin is refused, without being read, when it is a link that
  leaves or has one anywhere inside; so is a whole `.opencode/plugins/` that
  leaves its project. Declare a plugin that needs such a link inside it.
- A discovered plugin with more than 20,000 files and folders is refused.
- A folder `plugins_terminal.toml` names, on or off, is the terminal's and is
  not discovered. A declaration in `plugins.toml` still counts.

## Local sources only

A source is a path on this machine. The closed, case-sensitive list of remote
prefixes is refused before the path is resolved or anything could be fetched:

`github:`, `git@`, `git://`, `ssh://`, `git+ssh://`, `git+http://`,
`git+https://`, `http://`, `https://`, `file://`, `npm:`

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
| `list` | Prints every declared and discovered plugin with its source, its declared hooks, its current load result and, last, its `origin`, without running a hook. `--builtin` adds the built-in inventory, which is explicitly empty because no built-in plugin registry exists. A valid manifest exits 0 even when a plugin fails to load; an unreadable or invalid manifest or configuration exits 1. |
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
