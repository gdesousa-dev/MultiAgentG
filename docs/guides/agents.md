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
| `mode = "plan"` | `mode = "subagent"` | subagent, `build`: the replaced alias leaves nothing behind |
| `execution = "plan"` | `mode = "build"` | refused |
| `mode = "build"` | `execution = "plan"` | refused |

A project layer that overrides an agent written by the product therefore uses `execution`, not a
legacy `mode`.
