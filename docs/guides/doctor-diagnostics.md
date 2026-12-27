# `mag doctor`: the configuration it reads, and the rule set it resolves

`mag doctor` checks the environment and, since B-20, also **says where the configuration
comes from and what it resolves to**. The second block of its output is the one this guide
describes; the environment checks above it are the ones
[`environment-and-tests.md`](environment-and-tests.md) describes.

```
$ mag doctor --proyecto D:/repo
[ ok ] python       Python 3.14.0
[ ok ] puerto       127.0.0.1:8099 libre
[ ok ] estado       C:\Users\<user>\.multiagentg
[ ok ] instancia    lock disponible
[warn] agentes      aider, claude, opencode
[skip] ollama       no hay nada en 127.0.0.1:11434

6 comprobaciones, 0 con error.

Configuration in force (paths and merged result):
  state directory C:\Users\<user>\.multiagentg (MULTIAGENTG_HOME)
  database        C:\Users\<user>\.multiagentg\mag.db (absent)
  project layer   D:/repo/.mag (exists)
  system layer    C:\ProgramData\multiagentg
  sources (state directory):
    prefs.toml    exists (sections: general)
    permisos.toml exists (1 rules)
    hooks.toml    absent: every hook is in `allow`
    agents.toml   absent: no agent is declared
    brains.toml   absent: no brain profile; `mag health` and `mag brain` refuse here
  sources (project layer):
    prefs.toml    exists (sections: agent)
    permisos.toml exists (2 rules)
    hooks.toml    absent: every hook is in `allow`
    agents.toml   absent: no agent is declared
  sources (system layer):
    prefs.toml    missing
    permisos.toml missing
    hooks.toml    missing
    agents.toml   missing
  managed: not applicable (macOS only)
  merged result
    prefs     appearance.theme=dark, general.auto_accept=false, ..., agent.mode=plan
    agent     mode=plan, permission=preguntar
    hooks     pre_tool=allow, post_tool=allow, pre_message=allow, post_message=allow
    held back prefs.toml agent.permission: looser than what governs without the project
    rules     1, from the state's permisos.toml
        1  bash     git status*                  allow
    rules     2, from the project layer (.mag/permisos.toml): they only add limits, the stricter verdict wins
        1  bash     npm run *                    deny
        2  read     *.secret                     deny
```

## Where each line comes from

| Line | Source |
|---|---|
| `state directory` | `infrastructure/doctor.py:default_state_dir()` — the same resolution every command uses, honouring `MULTIAGENTG_HOME` |
| `database` | `<estado>/mag.db`, the registry of failures (`mag health`, `mag reset`) and of band measurements (`mag ladder`) |
| `project layer` | `<proyecto>/.mag`, the per-project layer of P-120; the flag `--proyecto` names the project's working directory |
| `system layer` | the directory of the machine's administrator, whose files win over the other two ([managed-config.md](managed-config.md)) |
| `managed:` | the macOS managed preferences, the highest layer: `not applicable (macOS only)` elsewhere, and not read yet by this version on macOS |
| `sources (…)` | one line per file of each layer: the files the product already reads (`prefs.toml`, `permisos.toml`, `hooks.toml`, `agents.toml`, `brains.toml`), read by those same readers |
| `merged result` | what the execution gate resolves for that layer: `gate_ejecucion.leer_contexto` for the rules, `mag_api.leer_prefs` and `mag_api.leer_hooks` for the rest |

Nothing here reads a configuration file a second way: the readers are the product's own, so
a line cannot disagree with what the product read, and a corrupt file is reported with the
reason its reader gives. In the system layer a file that is not there is `missing`, and one the
product would refuse says `exists but cannot be read` with the reason, the values of
`presupuesto`, `websearch`, `code_mode`, `image_gen` and `server` included.

When the gate denies everything, the merged result says so and why
(`agent     the gate denies everything: …`): that reason names the key and never a value that a
reference resolved to.

## The layers, and who wins

Lowest first:

| Layer | Where | Scope |
|---|---|---|
| the defaults | `domain/risk/reglas.py:REGLAS_DEFECTO`, `mag_api.PREFS_DE_*` | what governs when no file says anything |
| the state | `<estado>/{prefs,permisos,hooks,agents,brains}.toml` | the whole installation |
| the project (P-120) | `<proyecto>/.mag/{prefs,permisos,hooks,agents}.toml` | the keys it names, and only to tighten the ones that are limits; everything else keeps the state's value |
| the system | `<system directory>/{prefs,permisos,hooks,agents}.toml` | the keys it names, over any project and user |
| managed (macOS) | the managed preferences | above the system; not read yet by this version |

A project's `reglas` are limits added to the ones in force, so the report lists both sets, and
the stricter verdict of the two wins. With an agent declared (P-125), `agent.definition` names an
entry of `agents.toml` and it is THAT definition's rule set that governs, not `permisos.toml`; one
the project selects is listed with what governs without the project. The system's `reglas` hold
next to a definition's too.

A value of the project that is looser than what governs without it is not in force. The merged
result shows the one that is, and the `held back` line names the file and the key
([managed-config.md](managed-config.md#a-project-only-adds-limits)).

## No secret in the output

`mag doctor` prints paths, names, counts and verdicts. A value that carries a credential is
not printed: the report says that it carries one and of what kind, using the product's own
rule (`domain/secretos.py:hallazgos`), so pasting the output into a ticket does not hand out
an account. The same reasoning that keeps the proxy password out of the network section
(`network-and-tls.md`) keeps a credential out of this one.

## What `mag doctor` does not do

It does not repair anything, and the configuration block does not change its exit code: the
environment checks above still decide it. A configuration file that cannot be read is
reported there with its reason, and the fix is `mag env`, `mag secreto` or the editor, never
a manual edit inside the file.