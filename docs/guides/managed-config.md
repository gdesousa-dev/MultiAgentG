# System and managed configuration

What the machine's administrator declares wins over what a user or a repository
declares. The product only reads these files: every write goes to the state
folder.

## Precedence

Lowest first; each later layer wins, per key, for the keys it declares:

| Layer | Where | Written by the product |
|---|---|---|
| state | the state folder (`MULTIAGENTG_HOME`) | yes |
| project | `<working directory>/.mag/` | no |
| system | the system directory below | no |
| managed (macOS) | the managed preferences below | no |

### A project can lift what the user denied

> **Your own denials do not protect you from a repository you open.** A project's
> valid `.mag/` folder wins over the state folder, also when what it declares is
> looser. Only the system layer resists it.

What the files of a project can loosen, each one without asking:

| The project declares | What it replaces of the state folder |
|---|---|
| `agent.mode` in `prefs.toml` | `plan` becomes `build` |
| `agent.permission` in `prefs.toml` | `preguntar` becomes `automatico` or `bypass` |
| `agent.definition` in `prefs.toml` | the modes and the whole rule list become those of the agent named, which the project's own `agents.toml` may declare |
| `reglas` in `permisos.toml` | the whole list: every `deny` of the user is gone, not only the ones it contradicts |
| a hook in `hooks.toml` | that hook's mode: `pre_tool = "deny"` becomes `allow` |

A restriction that has to hold in any repository belongs in the system
directory. Before working in a repository you do not trust, look at its `.mag/`
folder, or run `mag doctor --proyecto <directory>`, which prints the result.

The protected paths (the `.env` of the state folder, the environment of the
processes) are not part of any layer: no file lifts them. A project file that
cannot be read or is not valid does not loosen anything either: the gate denies
everything (below).

## Where the system directory is

| Platform | Directory |
|---|---|
| Windows | `%ProgramData%\multiagentg` (without `%ProgramData%` every read fails) |
| Linux and other POSIX | `/etc/multiagentg` |
| macOS | `/Library/Application Support/multiagentg` |

A read never creates it. It accepts the same files as the state folder:

| File | What a system declaration does |
|---|---|
| `prefs.toml` | each declared key wins; a key it does not declare keeps the lower value. A nested table (`media.image`, `server.env`) is one key |
| `hooks.toml` | merged by hook name; a declared hook keeps the system's mode |
| `permisos.toml` | only `reglas`. A declared list replaces the lower ones. `recordadas` and every other key are refused: remembered approvals belong to the state folder |
| `agents.toml` | merged last over the same name: scalars replace, `request` maps merge, rules append. Contradicting a declared `brain` is refused |

Each `.toml` file may instead be written as its `.jsonc` twin; with both, the
`.toml` one is read.

The sections of `prefs.toml` accepted there are the ones of
[config-schema.md](config-schema.md) plus `presupuesto`, `websearch`,
`code_mode`, `image_gen` and `server`. Any other section or key is refused, a
mistyped key of those five and of a nested table (`media.image`) included. The
names under `server.env` are the administrator's own.

A definition of an agent does not loosen what the system declares.
`agent.mode = "plan"` and `agent.permission` cap the definition's. The `reglas`
of the system's `permisos.toml` and the definition's own are both evaluated and
the stricter verdict wins:

| The last system rule that matches | What happens to the action |
|---|---|
| `deny` | denied |
| `ask` | confirmed, also when the definition allows it or runs in `automatico` or `bypass`; a subagent, which has nobody to ask, is refused |
| `allow` | the definition decides: an exception of the system (`deny git*`, then `allow git status*`) stays one |
| none | the definition decides |

Without a definition the system's list is the only one, and there an `ask` rule
leaves the decision to the permission mode, as in any other `permisos.toml`:
declare `agent.permission` too to have those actions confirmed.

## `{env:}` and `{file:}`

Only the keys of `prefs.toml` that the published schema marks as substitutable
accept a reference; a relative `{file:}` path is relative to the system
directory. The other files and the sections outside the schema keep their
strings literal. No file of this layer may carry a credential.

## When a file cannot be honoured

A file that is not there declares nothing. A file that is there and cannot be
read or parsed, that carries a credential, an unknown key or an invalid value,
or a reference that cannot be resolved, is an error. No lower layer and no
default takes its place:

- the execution gate denies everything and says why, except for an invalid value
  of `presupuesto`, `websearch`, `code_mode`, `image_gen` or `server`, which the
  gate does not use: that one stops what reads the section, and `mag doctor`
  reports it;
- `mag server` and the other commands that need the setting stop with the reason;
- the routes of the server answer `500` with the reason.

A `prefs.toml`, `permisos.toml` or `hooks.toml` of the state folder or of a
project makes the gate deny everything too, whichever layer decides in the end,
when it:

- is there and cannot be opened (a lock, an access rule) or parsed; only a file
  that is not there declares nothing;
- has an unknown section, key, hook or hook mode, so a mistyped restriction does
  not pass for one that is applied;
- has an invalid value. The reason names the key, never a substituted value.

A default in its place could allow what the user or the administrator forbade.
The sections of `prefs.toml` that other modules model (`presupuesto`,
`websearch`, `code_mode`, `image_gen`, `server`) are left to them in these two
layers: an unknown key of theirs is ignored and an invalid value leaves their
defaults, with a line in the log.

The readers that are not the gate still degrade, with what the system declares
in force over the defaults.

While the system declares `reglas`, `PUT /api/permisos` answers `409` and stores
nothing: the list an editor sends back is the system's, and it would replace the
user's own rules. Those stay in the state file and hold again when the system
stops declaring `reglas`.

A write answers what is in force, not only what it stored:

- `PUT /api/prefs` answers the preferences with the system's keys over them;
- `PATCH /api/hooks/<name>` answers the system's mode when it declares one;
- `GET` and `PUT /api/modos` answer the two modes the gate enforces: those of
  the agent's definition when `agent.definition` names one, capped by the
  system's. When the gate denies everything they carry `motivo`, the reason, and
  `GET` says `puede_ejecutar: false`.

## Checking it

`mag doctor --proyecto <directory>` lists every source of each layer and its
status, the merged result and where the rules come from. A value that came from
a reference is shown as `<hidden: substituted>`.

## Managed preferences (macOS)

Delivered by the next revision of this work: this version does not read them.
The layer will be `/Library/Managed Preferences/dev.multiagentg.app.plist` and
the one of the user under `/Library/Managed Preferences/<user>/`, above the
system directory. `mag doctor` says `managed: not applicable (macOS only)`
everywhere else.
