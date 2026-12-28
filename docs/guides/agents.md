# Declared agents

`agents.toml` declares agents, in the state directory and, per project, in
`<project>/.mag/agents.toml` (or `agents.jsonc`). A project entry with the name of a state agent
overrides it: scalars replace, the `request` maps merge and the rules append.

```toml
[[agents]]
name = "reviewer"
brain = "openai"            # a profile of brains.toml
mode = "all"                # where it may be invoked
execution = "plan"          # what it may execute
permission = "preguntar"    # preguntar, automatico or bypass
tools = ["terminal", "file_editor"]
```

## Two axes

| Field | Values | Omitted | What it decides |
|---|---|---|---|
| `mode` | `primary`, `subagent`, `all` | `primary` | where the agent may be invoked: as the agent of a conversation, as a subagent, or both |
| `execution` | `plan`, `build` | `build` | what the execution gate lets it do: `plan` proposes and only runs what reads |

`permission` is required and is unchanged. Everything the product writes carries both axes.

## Migration from `mode = "plan"` and `mode = "build"`

A declaration with `mode = "plan"` or `mode = "build"` is still read, as `mode = "primary"` with
that `execution`. The file is not rewritten. The server logs one warning per process for each file,
agent and value; write `mode` and `execution` to silence it.

The old and the new form cannot be mixed: a legacy `mode` together with an `execution` is refused,
even when both say the same. The check is made once, on the merged declaration, so:

| State entry | Project override | Result |
|---|---|---|
| `mode = "plan"` | `mode = "subagent"` | disabled: the user's agent takes primary calls only, and a project does not open another way in |
| `mode = "all"` | `mode = "subagent"` | subagent |
| `execution = "plan"` | `mode = "build"` | refused |
| `mode = "build"` | `execution = "plan"` | refused |

A project layer that overrides an agent written by the product therefore uses `execution`, not a
legacy `mode`. It narrows the agent and never widens it: a looser `execution`, `permission`, `mode`,
`tools`, `steps` or `disabled` is held back
([managed-config.md](managed-config.md#a-project-only-adds-limits)).

## Who may run as what

`agent.definition` in `prefs.toml` selects the primary agent. It takes an agent with
`mode = "primary"` or `"all"` that is not disabled.

| Where | What happens with an unknown, disabled or `subagent` agent |
|---|---|
| `PUT /api/prefs` | 400, nothing written. It judges the state registry only: an agent that only a project declares is selected from that project's `.mag/prefs.toml` |
| Starting or forking a conversation (server, ACP) | 403 `agente_no_invocable` before anything is created, judged on the state and project layers merged |
| `mag run --agent`, `mag acp --agent` | refused before a model is resolved |
| The execution gate, in a conversation already open | everything is denied, with the reason |

With no `agent.definition`, the same check is made on the agent that governs by default (below).

`hidden` removes an agent from the listings and from the catalog the model sees; it is not a
permission, so a hidden agent is still callable by its id. `disabled` removes it from both.

## The agents that ship with the product

Four agents exist without being declared. They run on the default brain in force (`default_profile`
of `brains.toml`), with its model, and all of them carry `permission = "preguntar"`:

| Agent | `mode` | `execution` |
|---|---|---|
| `build` | `primary` | `build` |
| `plan` | `primary` | `plan` |
| `general` | `subagent` | `build` |
| `explore` | `subagent` | `plan` |

With no `agent.definition`, `build` or `plan` governs, by the global execution (`agent.mode`), and
the global permission mode takes the place of its own; the server, `mag run` and the gate make the
same choice. Selecting one of them by name uses the permission of the agent instead. Their rules are
added after the rules in force (`permisos.toml`), while an agent you declare keeps only its own.

An entry with one of these names overrides it, like any other override: `permission`, `model`,
`tools`, `steps`, `hidden` or `disabled` replace, `request` merges and the rules are added.

```toml
[[agents]]
name = "build"
permission = "automatico"   # also when `build` governs without being selected
```

What their rules add, in the names a rule of `permisos.toml` uses:

| Agent | Rules it adds |
|---|---|
| `build` | `pregunta` allowed; reading `*.env` and `*.env.*` asks, `*.env.example` is allowed |
| `plan` | `pregunta` allowed; `edit` denied except inside `<state>/plan/` |
| `general` | `pregunta` and `subagent` denied |
| `explore` | everything denied except `bash`, `read`, `glob`, `grep`, `webfetch`, `websearch.use` and `external_directory`; the environment files as in `build` |

- **What you deny stays denied.** A `deny` of the state's `permisos.toml`, of the project's
  `.mag/permisos.toml` or of your own entry for the agent wins over these rules in every permission
  mode, `bypass` included. Each file is checked on its own, so a project list that leaves out a
  `deny` of the state does not remove it.
- **Environment files.** The default denial of `*.env` applies until one of these agents governs:
  `build` and `explore` ask instead in `preguntar`, for the file tools and for what a shell command
  reads; `automatico` and `bypass` read them unasked. To keep them closed, declare `read *.env deny`
  (or `ask`). The `.env` of the state directory is denied always.
- **`plan` writes its own files and no other.** The file tools may create and change files strictly
  inside `<state>/plan/` (the state directory with links resolved); a shell command may not, nor may
  any other agent whose execution is `plan`. Its system prompt gains one instruction: to write a
  plan file only when the user asks for a plan, and to send whoever wants it done to `build`. A
  `deny` of yours, the `pre_tool` hook and the protected paths still come first.
  No formatter runs on a file of that folder: it would run the configuration files found there.
- **`explore` only reads.** Its shell runs what the `plan` execution lets through, and it is the only
  agent in that execution that may search the web.
- **With their own `preguntar`, `general` and `explore` ask you** for whatever would be confirmed;
  `permission = "automatico"` in an override lets `general` edit files without asking.
- Neither of them can call another subagent.

- The brain cannot be changed. An override may repeat the default brain, and one that names another
  is refused, also when it named the default and the default has changed since.
- An override that does not hold, or that disables the agent in charge, makes the gate deny
  everything with the reason. A mistake in some other agent does not.
- Without a `brains.toml` that loads there are no such agents, and the global modes and rules decide.

## The tools of a conversation

A conversation is offered `terminal`, `file_editor`, `task_tracker`, `glob`, `grep`, `webfetch`,
`websearch`, `pregunta` and `execute` ([ADR-0088](../adr/0088-the-default-tool-set-of-the-agent.md)).

| Tool | Offered when |
|---|---|
| `websearch` | search is enabled and the provider has its key, or your own `prefs.toml` names `tinyfish` or `claude-agent`; a project cannot name the provider |
| `pregunta` | somebody can answer: not in `mag run`, `mag acp`, an automation or a subagent |
| `execute` | `node` is on PATH |

`grep` answers `path:line: text`, at most 200 lines of 500 characters. `grep` and `glob` leave out
the files the agent could not read without being asked, and say how many. An agent's `tools` and
the `--tools` flag of `mag run` and `mag tui` only narrow the set. A subagent without declared
`tools` keeps `terminal`, `file_editor` and `task_tracker`.

`file_editor create` replaces an existing file only after the conversation viewed it whole (or
created it) and while it has not changed; `undo_edit` brings the previous content back.

In `automatico` only dangerous commands are asked: those of a high risk, declared or classified, and
those of a fixed list (`domain/commands/dangerous.py`), which no `allow` rule dispenses. A risk
nobody can tell does not ask, for any tool or command. A `deny` rule, an `ask` rule you or the
project wrote and the `pre_tool` hook still hold.

Reading or changing a secret file and writing outside
the project also ask. Secret files are `.env` forms, git, netrc, npm, PyPI and Postgres credential
files, SSH private keys, `.pem`, `.key`, `.p12`, `.pfx`, `oh_secret_key` and what is under `.ssh`,
`.aws`, `.gnupg`, `.kube` or `.docker`. Answer once (`ctrl+a` in `mag tui`), always (`ctrl+s`, or "Permitir siempre" in
the Canvas) or no. Always is one file or one folder, kept in your `permisos.toml`; the confirmations
screen lists and revokes it. A wildcard that reaches a secret file asks too. A subagent's question
is answered for that action alone. Where nobody can answer, it is refused.

It also asks before what a project brings: a hook, a skill's command, an MCP server and each of its
tools that your own settings do not declare, with the same command, arguments, variables and folder.
Always is that command in that project; for a server, a change in any of them asks again, after a
one-time answer too. A Code Mode
script asks every time, and after a `cd` the two checks above start from the terminal's directory.

## Rules that name a tool, and `*`

A rule names a tool as in `permisos.toml`. Two forms are worth knowing:

- `herramienta = "*"` in a `deny` rule is every tool, those without a path or an argument included.
  In an `allow` or an `ask` it matches nothing. `finish` and `think` cannot be denied.
- `herramienta = "subagent"` is calling a subagent, with its name as the pattern:
  `subagent explore allow` calls `explore` without asking.

## Subagent conversations at the gate

A subagent's conversation carries three tags: `maginvocation=subagent`, `magagentid` (the declared
agent) and `magparentid` (the conversation that asked for it). Only the server writes them: the API
answers 400 `reserved_tags` to a request that creates, changes or forks a conversation with any of
them, and a conversation that carries them without the server having opened it as a subagent runs
nothing. The gate, and every tool that reads
the gate again while it runs, decides it with that agent's own definition and never with the
parent's. A conversation with some of the three tags and not all of them runs nothing.

What a subagent would have to confirm is asked to you in the tray of confirmations, which the
canvas also shows over any screen. The entry names the subagent and what it wants to run, your
answer covers that action alone, and after five minutes without one it is refused. Where nobody
can answer (`mag run`, an editor, an automation) it is refused at once.

## The `request` overlay on disk

An overlay may carry a credential, so its values are only where you write them: in `agents.toml`. A
conversation stores whose overlay its calls carry (the agent, its brain and the directory it is
declared in), and each call reads the values again as it leaves.

| Since the conversation was opened | Its next call |
|---|---|
| the values changed | carries the new ones |
| the agent was removed, disabled or is no longer for that kind of call | is refused, and says why |
| the agent is declared for another brain | is refused: the values are for that one |
| its model was chosen again | carries what that model has, and nothing of the agent on a server without a port of its own |

The reference is signed with a key of the state folder (`request-overlay.key`) and is taken out of
everything a client sends, so it cannot be written or reused from outside. The values only leave
towards the brain the agent is declared for: a call that goes anywhere else is refused.

Conversations of older versions stored the values. They are cleaned when they are opened, their
subagents and events included. If an agent still declares those same values, the conversation goes on
as that agent. If none does, it needs its model chosen again. An older conversation whose model had
extra headers that you wrote is in that case too, because nothing on disk says whose they were.

An exported conversation has no values, and an imported one does not call as an agent of the same
name in its new home. A provider may repeat in an error what it was sent: that text is stored without
the values. Those of fewer than 8 characters are left in it, because they are ordinary words.

## Calling a subagent

The `task` tool (the `task_tool_set` tool of a conversation) launches the declared agents whose
`mode` is `subagent` or `all`. Only declarations of `agents.toml` run: the name is literal, so
`default`, `bash` or a built-in name of the tool library run nothing unless an agent is
declared with that name. `general` and `explore` are the agents described above, never the tool
library's.

The `subagent` tool launches the same agents without holding the conversation, and is told in
[subagents in the background](subagents.md). What follows holds for both.

Each child takes from its own declaration, read again on every call:

| From the declaration | What the child gets |
|---|---|
| `brain`, `model`, `request` | its own LLM and summarizer; nothing of the parent's brain, headers or body |
| `tools` | those tools; with none declared, `terminal`, `file_editor` and `task_tracker` |
| `permission`, `execution`, `reglas`, `steps` | the gate's decision, as above |
| `name` | its own `monthly_agent` budget: its calls through `/v1` are not the primary agent's ([monthly budget](monthly-budget.md)) |

The `request` overlay of any agent, primary or subagent, reaches the brain its call names. When that
brain fails and another answers, the overlay stays behind: it may carry a credential of the first.
What a conversation keeps of it on disk is told in [the overlay on disk](#the-request-overlay-on-disk).

The parent's directory decides which project layer applies, so two projects may declare the same
name differently. The child keeps the parent's run limits and security analyzer.

A follow-up (`resume`) goes only to a child of the same conversation and names the same agent it was
created with; a different one is refused, as is an agent removed, disabled or turned primary-only in
the meantime. A subagent cannot call another subagent.
