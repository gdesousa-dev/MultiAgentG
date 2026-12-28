# Terminal plugins: what the terminal mounts, in its own manifest

Terminal plugins are the CLI-only family of the plugin system: what the
terminal (the `mag` CLI and `mag tui`) mounts, as opposed to what runs
*inside the turn* (the hooks a plugin exposes, which `plugins.toml` declares).
They are configured apart from the rest, they survive a server that runs
somewhere else, and their enable/disable is ordered and carries options.

## Where they are declared

In the state directory —the one `mag doctor` says `prefs.toml` lives in— and
in a file of their own, **not** in `plugins.toml`:

```toml
# <state>/plugins_terminal.toml — the terminal's own manifest.

# One list, processed in order. Each entry is an id (a folder of `plugins/`),
# `-` before an id or a prefix wildcard turns matching plugins off, and a
# later id turns a plugin back on: the last entry that names it wins.
plugins = [
  "*",                                   # everything discovered turns on
  "-equipo.aviso",                       # one plugin off
  "-equipo.*",                           # a whole namespace off (prefix wildcard)
  "equipo.aviso",                        # ...and back on again, later entry wins
  { name = "falso-de-b33", options = { compacto = true, lineas = 3 } },
]
```

`plugins/` (the same folder `plugins.toml` loads from) is the discovery: every
folder whose name is a valid id —lowercase letters, digits, `.`, `-` and `_`—
is a plugin. One directory carries both entries together, so the same folder
can expose hooks for the turn *and* be mounted by the terminal; the two
families keep their own manifest. A folder this list names, on or off, is
not discovered for the turn (`docs/guides/plugins.md`, "Discovery"): only an
entry of `plugins.toml` puts it there. The terminal itself discovers only
`plugins/`, never a project's `.opencode/plugins/`.

With no `plugins_terminal.toml` nothing runs, which is the safe side, and an
entry that names nothing is refused with its reason instead of being silently
ignored: a typo in `-team.stauts` would otherwise fail to disable
`team.status` in silence.

| What the entry is | What it does |
|---|---|
| `id` | turns that plugin on |
| `-id` | turns that plugin off |
| `*` | turns every discovered plugin on |
| `-prefijo.*` | turns every id starting with `prefijo.` off |
| `{ name = "id", options = {...} }` | turns that plugin on, with its options |

## What "survives a remote server" means

The list is read from the state directory the **terminal** names
(`MULTIAGENTG_HOME`, the directory `mag doctor` reports) and never from the
server. The server answers for the turn's side (`GET /api/plugins` says what
`plugins.toml` declared), so nothing of this list is the server's to give: a
server started over another state directory (`mag server --data-dir`), or one
on another machine in a setup that has one, leaves the terminal's list
exactly as it is declared. In this environment the remote server is simulated
that way —its state folder is another directory—, which is the whole
mechanism and not an approximation of it.

## Where the order is visible

- **`mag plugins-terminal list`** prints one line per plugin in the order the
  manifest gave them, with the state the last entry left and the options next
  to the name:

  ```text
  a-uno          activo    (activado por '*')
  equipo.aviso   apagado   (apagado por '-equipo.aviso')
  falso-de-b33   activo    opciones: compacto=True, lineas=<integer>
                           (activado por 'falso-de-b33 con opciones')
  rechazado: falso-de-b3 — ningún plugin descubierto se nombra así (...)
  ```

  Each line, here and in `mag tui`, ends with `enabled`, `origin`,
  `deciding_control`, `control_origin` and `options`; of the options it says the
  keys and value types, never a value other than a boolean. The layered `control` arrays of `plugins.md` do not apply to this
  family.

  It reads the `--state-dir` given and writes nothing: `plugins_terminal.toml`
  is written by hand. The separate `plugins.toml` manifest may be written by
  hand or changed with `mag plugin add` and `mag plugin remove`; see
  `docs/guides/plugins.md`.
- **`mag tui`** paints the same list in its own panel, from the same
  directory, before asking the server anything: a server that does not answer
  leaves the list exactly where it was declared.

## What a terminal plugin does not get

- **No execution path of its own.** What this family decides is state (on,
  off, options), never permission. A terminal plugin whose directory carries
  hooks exposes them through `plugins.toml`, and running them goes through the
  same execution gate every other command surface goes through —the gate
  wraps the vendored hook executor, so a plugin cannot escape it.
- **No second configuration mechanism.** The knobs of the product live in
  `prefs.toml` (and a project's `.mag/prefs.toml` layer); this family is a
  manifest like `plugins.toml`, which is where the product already declares
  what a plugin is. It adds no environment variable: the `MAG_PLUGINS`
  switch of the system turns the whole plugin system off, this family
  included.
- **No second loader and no second format.** The folders are read by the same
  machinery that reads `plugins.toml`; loading a plugin for real is the
  vendored SDK's job, in the general family.