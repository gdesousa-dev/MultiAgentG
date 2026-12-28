# System and managed configuration

What the machine's administrator declares wins over what a user or a repository
declares. The product only reads these files: every write goes to the state
folder.

## Precedence

Lowest first; each later layer wins, per key, for the keys it declares. A project
is the exception: where a key is a limit it only tightens it (below).

| Layer | Where | Written by the product |
|---|---|---|
| state | the state folder (`MULTIAGENTG_HOME`) | yes |
| project | `<working directory>/.mag/` | no |
| system | the system directory below | no |
| managed (macOS) | the managed preferences below | no |

### A project only adds limits

> **A repository you open cannot lift what you denied.** What its `.mag/` folder
> declares is decided together with what would govern without it, and the stricter
> of the two applies ([ADR-0086](../adr/0086-the-stricter-rule-wins-over-a-project.md)).

"Without it" is your state folder with the system's keys over it. A default you
never touched is yours too: a project does not raise it.

| The project declares | What it can do | What it cannot do |
|---|---|---|
| `agent.mode` in `prefs.toml` | `build` to `plan` | `plan` to `build` |
| `agent.permission` in `prefs.toml` | towards `preguntar` | towards `automatico` or `bypass` |
| `agent.definition` in `prefs.toml` | select an agent | give it more than you have without it, whoever declares it |
| an agent in `agents.toml` | narrow one of yours: `execution`, `permission`, `mode`, `tools`, `steps`, `disabled`, one more rule; or declare its own | widen any of those, or bring back a `disabled` one |
| `reglas` in `permisos.toml` | deny or ask about something you allow | lift a `deny` or an `ask` of yours |
| a hook in `hooks.toml` | `allow` to `ask` to `deny` | the way back |
| `presupuesto`, `websearch`, `code_mode`, `image_gen`, `media.image`, `tool_output` | lower a cap, raise a declared price, switch off | raise a cap, lower a price, switch on |
| `provider` of `websearch` and `image_gen` | nothing | choose it: a provider spends your credentials or money |
| `diagnostics` | switch capture off | switch it on: you opt in, or the system does |
| `terminal.shell`, `server` | nothing | set them: a shell is a program that runs with the first command allowed, and `server` reaches past the project's folder |

The rest of `prefs.toml` (theme, keybinds…) is a choice
and not a limit: the project's wins, unless the system declares the key.

How it is decided:

- each action is decided once with the project's rules, read after yours, and once
  without them. Your exceptions inside your own denials (`deny git*`, then
  `allow git status*`) keep working, and what a project's rules do not name stays
  as you have it;
- an `allow` of a project never answers a question of yours. It counts only where
  your own configuration allows the action too;
- what **you** choose is yours: a definition of your own `agents.toml` that you
  select, the modes you set in the interface, `mag run --permission`. An agent that
  only the project declares gets no more than you have without it, also when you
  select it;
- an answer you ask to remember (`recordadas`) is kept in the state folder and
  works inside a project. A repository cannot ship one: its `permisos.toml` accepts
  `reglas` and nothing else, and with any other key the gate denies everything. A
  remembered answer does not lift a `deny`.

What was held back is told where the value in force is told: `mag doctor
--proyecto <directory>` has a `held back` line, `mag run` a notice, and a refused
or pending command the list `retenido`, all with the file and the key and never
the value. A refusal that the project's rules did not lift says so in its reason.

The protected paths (the `.env`, the `prefs.toml` and the store's `settings.json`,
the environment of the processes) are not part of any layer: no
file lifts them. Nor can a project declare `[web]`. A project file that
cannot be read or is not valid does not loosen anything either: the gate denies
everything (below).

`plugins.toml` of the system directory is read too, with only its `control`
array (`plugins.md`).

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
| `hooks.toml` | merged by hook name; the system's mode replaces the user's |
| `permisos.toml` | only `reglas`. A declared list replaces the user's. `recordadas` and every other key are refused: remembered approvals belong to the state folder |
| `agents.toml` | merged last over the same name: scalars replace, `request` maps merge, rules append. Contradicting a declared `brain` is refused |

Each `.toml` file may instead be written as its `.jsonc` twin; with both, the
`.toml` one is read.

The sections of `prefs.toml` accepted there are the ones of
[config-schema.md](config-schema.md) plus `presupuesto`, `websearch`,
`code_mode`, `image_gen`, `server`, `web` and `diagnostics`. Any other section or key is refused, a
mistyped key of those seven and of a nested table (`media.image`) included. The
names under `server.env` are the administrator's own.

`[web]` caps instead of winning: `private_destinations` there is the most a user
may allow, `[]` allows nobody anything, and an entry the user did not write opens
nothing. What an entry is: [network-and-tls.md](network-and-tls.md#private-destinations).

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
  of `presupuesto`, `websearch`, `code_mode`, `image_gen`, `server` or `web`, which the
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
  `GET` says `puede_ejecutar: false`. They speak of no project: what one tightens
  is told by the doctor, the run and the refusal.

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
