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
| Starting a conversation (server, ACP) | 403 `agente_no_invocable` before anything is created, judged on the state and project layers merged |
| `mag run --agent`, `mag acp --agent` | refused before a model is resolved |
| The execution gate, in a conversation already open | everything is denied, with the reason |

With no `agent.definition` nothing changes.

`hidden` removes an agent from the listings and from the catalog the model sees; it is not a
permission, so a hidden agent is still callable by its id. `disabled` removes it from both.

## Subagent conversations at the gate

A subagent's conversation carries three tags: `maginvocation=subagent`, `magagentid` (the declared
agent) and `magparentid` (the conversation that asked for it). The gate, and every tool that reads
the gate again while it runs, decides it with that agent's own definition and never with the
parent's. A conversation with some of the three tags and not all of them runs nothing.

A subagent has nobody to confirm with, so what would ask for a confirmation is refused. With
`permission = "preguntar"` a subagent can only do what needs none; `automatico` lets it act within
its rules.

## Calling a subagent

The `task` tool (the `task_tool_set` tool of a conversation) launches the declared agents whose
`mode` is `subagent` or `all`. Only declarations of `agents.toml` run: the name is literal, so
`default`, `explore`, `bash` or a built-in name of the tool library run nothing unless an agent is
declared with that name. A conversation whose directory declares no subagent is offered none.

Each child takes from its own declaration, read again on every call:

| From the declaration | What the child gets |
|---|---|
| `brain`, `model`, `request` | its own LLM and summarizer; nothing of the parent's brain, headers or body |
| `tools` | those tools; with none declared, `terminal`, `file_editor` and `task_tracker` |
| `permission`, `execution`, `reglas`, `steps` | the gate's decision, as above |
| `name` | its own `monthly_agent` budget: its calls through `/v1` are not the primary agent's ([monthly budget](monthly-budget.md)) |

The parent's directory decides which project layer applies, so two projects may declare the same
name differently. The child keeps the parent's run limits and security analyzer.

A follow-up (`resume`) goes only to a child of the same conversation and names the same agent it was
created with; a different one is refused, as is an agent removed, disabled or turned primary-only in
the meantime. A subagent cannot call another subagent.
