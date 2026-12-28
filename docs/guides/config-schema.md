# The configuration schema: what `prefs.toml` accepts, and how it is read

All of the product's configuration lives in ONE TOML file, `prefs.toml`, read
from the state folder with a project's own layer (P-120) and the machine
administrator's layers over it. Until B-18
the contract of that file was implicit in a reader: nothing outside it could
say what the file accepts without reading its code, and a value that did not
fit was refused by a hand-written check nobody could look up.

Now the contract is data the product publishes. `src/multiagentg/domain/config.py`
declares it once —every section, every key, its type, its closed list of values
and its default— and `config.esquema()` answers the whole schema as a JSON-ready
dictionary, so a consumer reads the contract without importing a reader:

```python
from multiagentg.domain import config

schema = config.esquema()
```

The answer carries the file the schema governs, the four layers —state, project,
system and managed— with their precedence, the two substitution forms, every
section with its keys and the migration table.

The reader (`infrastructure/agent_server/mag_api.py`) derives its defaults, its
valid keys and its validation FROM that schema: what a read projects where the
document says nothing, what a write accepts as a key and what an invalid value
is refused with all follow from one declaration, so no reader carries a second
copy of the same rule. The test `test_b18_config_schema.py` checks the schema
against the reader and this guide against the schema.

## The schema

| Key | Type | Default | Accepted values |
|---|---|---|---|
| `appearance.theme` | enum | `"dark"` | `dark`, `light`, `auto` |
| `general.auto_accept` | bool | `false` | `true` / `false` |
| `general.wrap_lines` | bool | `true` | `true` / `false` |
| `general.pinch_zoom` | bool | `false` | `true` / `false` |
| `general.terminal_placement` | enum | `"side"` | `side`, `bottom` |
| `general.follow_up` | enum | `"steer"` | `steer`, `queue` |
| `general.tabs` | enum | `"horizontal"` | `horizontal`, `vertical` |
| `notifications.enabled` | bool | `true` | `true` / `false` |
| `shortcuts.command_menu` | keybind | `"ctrl+k"` | modifiers (`ctrl`, `shift`, `alt`, `meta`) and one key |
| `shortcuts.toggle_theme` | keybind | `"ctrl+shift+l"` | modifiers (`ctrl`, `shift`, `alt`, `meta`) and one key |
| `agent.mode` | enum | `"build"` | `plan`, `build` |
| `agent.permission` | enum | `"preguntar"` | `preguntar`, `automatico`, `bypass` |
| `agent.definition` | name | *(none)* | an agent name (`a-z`, `0-9`, `_`, `-`) or empty |
| `media.image.auto_resize` | bool | `true` | `true` / `false` |
| `media.image.max_width` | integer | `2000` | a positive whole number |
| `media.image.max_height` | integer | `2000` | a positive whole number |
| `media.image.max_base64_bytes` | integer | `5242880` | a positive whole number |
| `terminal.shell` | text | `""` | any text (empty when the mount decides) |
| `updates.mode` | enum | `"notify"` | `notify`, `disable` |
| `watcher.ignore` | glob list | `[]` | a list of non-empty globs |
| `tool_output.max_lines` | integer | `0` | a whole number `>= 0` (`0` = no cap) |
| `tool_output.max_bytes` | integer | `0` | a whole number `>= 0` (`0` = no cap) |
| `idle.unload_after` | integer | `0` | seconds (`0` = never) |

A key with **no** default —`agent.definition`— is valid without a value in it:
it is answered only when the file declares it, because for some keys an absent
value is a decision the product honors and inventing one would take it away
(P-125). The published schema omits its `defecto`, which is how a consumer
reads "absent is its value".

A value outside its type or its closed list is refused with the reason naming
the key (`agent.mode debe ser plan o build`), from the schema: the same
refusal the state file, a project's layer and the API write give.

## The layers, and which one wins

Lowest first: the state folder, the project, the system directory and, on macOS,
the managed preferences, which this version publishes and does not read yet. The
same file name is read from each folder and each later layer wins per key. This
is the project's layer over the state folder:

```toml
# The state folder (where 'mag doctor' says prefs.toml lives): every
# conversation on this machine.
[appearance]
theme = "light"

[general]
tabs = "vertical"
```

```toml
# A project's own layer, .mag/prefs.toml next to its working tree (P-120).
# What the project declares wins for the keys it names, except that it only
# tightens the ones that are limits (see below); everything it does
# not name keeps the value of the state folder.
[appearance]
theme = "dark"
```

Read with a working directory, that project gets `theme = "dark"` (the project
declared it) and `tabs = "vertical"` (the project did not, so the state folder
keeps it). A key the schema does not have is refused with its reason —a typo
must not silently configure nothing— and a section the schema does not have
too. In the state file the readers drop such a key, but the execution gate does
not: it denies everything until the file is right. Reading never writes: the
state file stays the only file that is written (P-120), and the merged result is
what the gate, the caps and the canvas read.

`general.auto_accept = true` turns the `preguntar` permission mode into `automatico`: dangerous
commands, secrets, writes outside the project and project commands are still asked about. It never
selects `bypass`, and a permission mode declared by the system, a project or an agent definition
still holds.

A key that is a limit is different: the schema publishes it with a `limite`, and
there a project only tightens. A looser value is held back and the one below it
stays, default included. They are `agent.mode`, `agent.permission`,
`general.auto_accept`, the caps of `media.image` and `tool_output`, and
`terminal.shell`, which a project does not set at all. The same holds for its
rules, hooks and agents in the other files:
[managed-config.md](managed-config.md#a-project-only-adds-limits).

Above both sits the machine administrator's system directory, which wins per
key over the project and the state folder and is never written: where it is, its
other files and how it fails are in [managed-config.md](managed-config.md).

The schema publishes this precedence in one sentence (`esquema()["precedencia"]`),
so the code, the tests and this guide cannot each say their own.

## `{env:}` and `{file:}` instead of a value

A value the schema types as text may declare where it comes from instead of
carrying it, so a file that travels with a repository does not carry the
machine's values:

```toml
# A project's layer, next to the repository:
[shortcuts]
command_menu = "{env:MAG_MENU}"     # read from the environment
toggle_theme = "{file:combo.txt}"   # read from that file, as text
```

- `{env:VAR}` reads the environment of the process. A variable that is not
  there is an ERROR naming the variable, never an empty value: a knob that
  silently reads as empty is a knob nobody can debug.
- `{file:ruta}` reads a file. A relative path is relative to the folder of the
  layer that declares it —the state folder for `prefs.toml`, the project's
  directory for a project's `.mag/prefs.toml`— and its surrounding blanks are
  removed, because a file written with an editor ends in a newline.
- A reference in a key the schema does not type as text (a boolean, a number)
  is refused with its reason instead of being coerced: a value that is not
  text does not become one by wishing.
- The resolution is the READ path only. What a file declares is what a write
  stores: the reference stays in the file, so no read ever rewrites a value
  and no value ever lands in a file by being read.
- A resolved value is named nowhere: not in a reason, not in a log, not in a
  listing. A `{file:}` may point at a file with credentials —that is one of
  the things the form is for— and only the value itself ever carries it.

## Migration warnings

A key written under a name the product no longer uses is the one thing a
reader could do silently: the projection would drop it and the file would keep
working while the knob it declares does nothing. The schema publishes a
migration table (`config.RENOMBRES`, a legacy key mapped to the key that holds
it now) and the read path uses it:

- in the **state file**, where an unknown key is dropped, the warning names the
  old key and the new one —once per process, because a read happens on every
  gate decision and the log must not fill with the same line;
- in a **project's layer** and in a **write**, where an unknown key is refused
  (P-120: a layer declares keys the product has), the refusal names the new
  key instead of answering "unknown".

The table is **empty today, on purpose**: the history of `prefs.toml` shows no
key of this file was ever renamed —the only key ever dropped from the default,
`agent.definition`, stayed valid under the same name (P-125)— so an entry
would name a migration that never happened. When one does, it goes in
`RENOMBRES` and every read of a file carrying the old name warns with the new
one; `test_b18_config_schema.py` proves the mechanism with an entry of its own.

## What is NOT in this schema

`prefs.toml` also carries sections whose models live in their own modules and
whose readers share one reading of the file (`mag_api.seccion_en_capas`), with the same
layers and the same precedence. They are named here so the published schema is
not mistaken for the whole file:

| Section | Model | Reader | Guide |
|---|---|---|---|
| `[presupuesto]` | `domain/budget.py` | `infrastructure/agent_server/presupuesto.py` | `monthly-budget.md` |
| `[websearch]` | `domain/websearch.py` | `infrastructure/agent_server/websearch_route.py` | `web-search.md` |
| `[code_mode]` | `domain/codemode.py` | `infrastructure/agent_server/codemode_body.py` | `code-mode.md` |
| `[image_gen]` | `domain/imagegen.py` | `infrastructure/agent_server/imagegen_body.py` | `image-generation.md` |
| `[server]` | `domain/server_env.py` | `infrastructure/agent_server/entorno_servidor.py` | |
| `[web]` | `domain/private_destinations.py` | `infrastructure/agent_server/web_destinations.py` | `network-and-tls.md` |
| `[diagnostics]` | `domain/diagnostics.py` | `infrastructure/diagnostics/policy.py` | `troubleshooting.md` |

`[web]` is the one section whose layers do not merge. It says which private
destinations the reads made for the model may reach, and only the state folder's
file allows any: a project that declares it is refused with its whole
`prefs.toml`, so the execution gate denies everything there until the section is
gone, and a system file that declares it only takes away from the user's list.

`mag_api`'s writer does not know those sections, so `PUT /api/prefs` refuses
them and the read of `/api/prefs` does not return them: they are written by
hand and read where they are applied, which is what keeps `absent` meaning
"no cap" (B-34) instead of a default somebody invented.

The other files of the state folder have contracts of their own and are not
part of this schema: `permisos.toml` (rules and remembered approvals),
`hooks.toml` (hook modes), `agents.toml` (declared agents, P-125).

## Where each knob is applied

| Knob | Where it is read and applied |
|---|---|
| `agent.mode`, `agent.permission`, `agent.definition` | the execution gate (`infrastructure/agent_server/gate_ejecucion.py`), the declared agent (`domain/agent_def.py`), the budget's identities (`presupuesto.py`) |
| `media.image` | the caps on the vendored read and attachment paths (`infrastructure/agent_server/media_limits.py`, `domain/media.py`) |
| `appearance.theme` | the UI (`/api/prefs`) |
| `shortcuts.*` | the keybind map of the interface |
| `general.*`, `notifications.enabled` | the UI (`/api/prefs`) |

`mag doctor --proyecto <dir>` prints the configuration sources of every layer and
the merged result, so what a machine actually has in force is one command away.