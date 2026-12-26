# Skills, commands and instructions: what a project declares and who decides

Three things a conversation has —the skills the agent may load, the commands it can
run and the instructions that arrive with its prompt— each had a place but no depth.
A skill was free to load in every mode, a command template already carried `agent`
and `model` in its frontmatter and the product threw them away, and an instruction
could only be a file with a fixed name.

This is what a project can declare now, and what decides after it does. Two rules
hold everywhere below:

- **Nothing here invents a new mechanism.** A rule is the `(tool, pattern)` pair
  `permisos.toml` already writes (`domain.risk.reglas.Regla`); a command is the
  frontmatter `application.comandos.parsear_frontal` already parses; a URL is a
  destination and the destination gate that already exists decides it. There is no
  second permission family, no second command parser and no second destination
  rule.
- **A refusal names its reason and never the content that caused it.** A credential
  is refused by the kinds `domain.secretos.hallazgos` saw
  (a provider key, a credential assignment, an address with credentials inside),
  the one rule the memories and the MCP writes already obeyed (P-121).

## Skills: a rule per skill

The vendored agent loads a skill through `invoke_skill`, whose only operand is the
name of the skill it loads, and whose `InvokeSkillTool` the registry keys by that
name. Until now only the `!`cmd`` inside a skill's content went through the gate
(`gate_superficies`, with `ORIGEN_SKILL`); the skill itself was ungated.

Now the skill is one more resource of the existing family, with `skill` as the
tool a rule names and the skill's own name as the pattern:

```toml
# The state folder of the product, or the project layer, .mag/permisos.toml
# next to the working tree (P-120): what the project declares wins for the keys
# it names, everything else keeps the value of the state folder.
[[reglas]]
herramienta = "skill"
patron     = "pdf-tools"
veredicto  = "deny"
```

The pattern is an fnmatch wildcard, so `deploy*` denies every skill whose name
starts with `deploy` and `*` denies them all. The last matching rule wins and,
with no rule, a skill follows its mode like any other tool: `preguntar` asks, the
two unattended modes let it through — the vendored tool declares itself
read-only, so what narrows it is a rule and not the hint.

Two names are deliberately not the same one: a rule writes `skill`, and the
action carries `invoke_skill`, which is what the vendored tool is called. Renaming
the tool changes no rule.

## Commands: what a command runs with

A command is a markdown template with frontmatter. Three fields decide what it
runs with, and they are the ones the frontmatter already had plus one:

| Field | What it names |
|---|---|
| `model` | the model the command runs with, as a name and not as an identifier resolved here |
| `agent` | the declared agent it runs as, so that agent's rules and tools decide |
| `subagent` | a subagent it dispatches to, from the same registry of agents |

```markdown
---
description: despliega el proyecto
agent: build
model: opus
subagent: auditor
---
Despliega $ARGUMENTS.
```

`modelo`, `agente` and `subagente` are optional: a command that declares none runs
with whatever the caller has, which is what every command did before. None of the
three infers anything — a name is checked for shape and resolved by the caller, the
same way a declared agent names its brain and the resolver reads the registry.

Three sources end in one command type (`domain.comando_def.Comando`), read by
`infrastructure.agent_server.comandos`:

- **a file**, `<cwd>/.mag/comandos/*.md`. The name of the command is the name of
  the file;
- **a plugin**, from the `commands/` folder of an admitted plugin. The loader
  already gives the plugin's path, and that is all this reads. Both are
  `comandos.catalogo(cwd, plugins)`, which is local and immediate;
- **a prompt of a MCP server.** A prompt is a name, a description and arguments,
  which is what a command is, so it is surfaced as one:
  `mcp_prompts.leer_de_servidores(mcp_prompts.servidores_declara())`. This one
  talks to the servers and may wait for an answer; with no server configured it
  answers the empty menu.

Rendering a template (`$ARGUMENTS`, `` !`cmd`` ``, `@file`) is unchanged and is
still `infrastructure/comandos_tienda.renderizar`; this is the declaration, not a
second renderer.

Reading the third source does **not** go through
`infrastructure.mcp.configuracion.listar`, although it answers the same mapping.
`listar` starts with `_preparar_estado`, which writes `OH_PERSISTENCE_DIR` into
the environment of the process that asks (`configuracion.py:322-334`, a
`setdefault` that stays). A reader of the menu is not `mag server` nor a
`mag mcp add`: it reads, it does not adopt a state directory, and a variable left
behind redefines where the NEXT write in the same process lands —a CLI given
`--state-dir` that writes to the default one, and fails somewhere else. So the
`MCPServer` bodies are read from the very store that surface reads, sorted the
way it sorts them, and the environment comes out of it untouched.

Two commands with the same name are told apart by a suffix (`revisar`,
`revisar-2`): a menu that is called by name never answers two things at once.

**What is not here, on purpose.** The route that LISTS commands is `mag_api`'s
(`GET /api/comandos`, `mag_api.py:1149-1160`): it answers the names of the state
layer's templates and its own test pins that contract
(`tests/multiagentg/test_mag_api.py:115-121` answers `{"comandos": ["init", "eco"]}`).
Hanging a second `/api/comandos` beside it would not widen it —
`register_mag_api` runs first inside `_registrar_rutas_propias`, so FastAPI would
answer the existing one and the new route would never be reached: a route that
looks mounted and is not. This revision declares the command and does not touch
the route that lists them; widening that route to carry what a command declares
(model, agent, subagent) and the three sources is a `mag_api` change, and it was
not this revision's edit surface. `comandos.registrar_rutas` is therefore a
documented no-op that says so, so nobody searches for the route that is not there.

## Instructions: extra files, globs and URLs

`infrastructure/reglas.py` reads, from the working directory up to the git top,
`AGENTS.md` and every `*.md` of `.mag/reglas/`: a fixed name, only. That reader
stays as it is; next to it a project may declare more, in
`<cwd>/.mag/instrucciones.toml`:

```toml
[[instrucciones]]
objetivo = "docs/guides/*.md"

[[instrucciones]]
forma    = "url"
objetivo = "https://raw.githubusercontent.com/dueno/repo/main/GUIDELINES.md"
nota     = "guidelines of the dependency"
```

- **A glob** is a pattern relative to the working directory. It is matched against
  the files that are really under it, so `docs/*.md` is several instructions and a
  pattern with `..` in it names nothing.
- **A URL** is a destination, and it is refused by the destination gate the
  agent's own `webfetch` goes through (`brain_health.destinos.motivo_de_bloqueo_web`,
  P-117), because the instruction layer has no more reach than the agent has.
  Refused: this machine (loopback, `0.0.0.0`, `::`) and link-local addresses
  (cloud metadata), however they are written, IPv6 forms that carry an IPv4
  address included. It is checked on the declared address, on every redirect and
  on the address the connection is about to reach. **Private network addresses
  (`192.168.x.x`, `10.x.x.x`) are reached.** Behind a proxy of the environment the
  proxy resolves the name, so only the check made before the request applies.
  Only http(s) is read, a declared address that carries a credential is refused (a
  signed address a server redirects to is followed), no credential of the user is
  sent (nor the proxy's password past the proxy), the answer is cut at 2 MiB, each
  address has 20 seconds in all and a page that cannot be read is said in the
  header instead of silently disappearing.
- **A file that is too large** (over 256 KiB) is not read: the header goes into the
  prompt, so its size is a decision.

The header is prepended to the prompt next to the rules block, so `mag run` builds
its prompt as *instructions + rules + what you asked*. A project that declares
nothing has the prompt it always had.

## What is not here

- A skill, a command or an instruction is not permission to do anything. A rule
  denies a skill by name; a command that runs something goes through the gate that
  already decides everything, and its declared agent narrows what it may do; an
  instruction is read, and *using* what it says is an action the gate decides.
- A credential never travels in one. `domain.secretos.hallazgos` refuses the
  target and the note of an instruction, and the description and the arguments of a
  prompt, before anything is read.
- A command does not carry a model identifier, and an instruction does not fetch
  anything the destination gate refuses: the reachable surface is the agent's own.
- The prompts of a server that is off (`enabled: false`), or that does not answer,
  are no prompts: one server that is down does not break the menu.