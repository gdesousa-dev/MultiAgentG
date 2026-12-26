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
`code_mode`, `image_gen` and `server`. Any other section or key is refused.

A definition of an agent in a lower layer does not loosen what the system
declares: `agent.mode = "plan"` and `agent.permission` cap the definition's, and
the `deny` rules of the system's `permisos.toml` hold over the definition's own
rules.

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

- the execution gate denies everything and says why;
- `mag server` and the other commands that need the setting stop with the reason;
- the routes of the server answer `500` with the reason.

A file of the state folder or of a project that the gate cannot read
(`prefs.toml`, `permisos.toml`, `hooks.toml`: broken, an unknown key, an invalid
value) makes the gate deny everything too: a default in its place could allow
what the user or the administrator forbade. A project may declare the sections
of `prefs.toml` that other modules model (`presupuesto`, `websearch`,
`code_mode`, `image_gen`, `server`).

The readers that are not the gate still degrade, with what the system declares
in force over the defaults. `PUT /api/prefs` and `PUT /api/modos` answer the
values in force, not only what they stored.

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
