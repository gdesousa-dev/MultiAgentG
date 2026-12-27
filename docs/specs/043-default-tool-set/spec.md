# Spec 043 · Default tool set of the agent

- **Status:** draft
- **Approval:** pending
- **Topic:** Give the normal agent the tools the product already has, let the user narrow them, and keep every call behind the execution gate.
- **Decisions:** Uses ADR-0002, ADR-0007, ADR-0037, ADR-0075 and ADR-0078. T3 writes the ADR of the default set.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-27 | Safe content search, question that never waits for nobody, default set, tool selection, overwrite of a read file | `tasks-r1.md` | open |

## Why

A normal conversation gets `terminal`, `file_editor` and `task_tracker` (`headless.TOOLS`, `DEFAULT_TOOL_NAMES` in `agent-server-adapter.ts`, the vendored profile default). `glob` and `grep` reach only the planner and `explore`, and `grep` returns file names. `webfetch`, `websearch`, `pregunta` and `execute` are registered but no normal agent asks for them. `file_editor create` refuses an existing file. An agent definition's `tools` narrows `mag run`, `mag acp` and subagents, not server conversations.

## Requirements

"Unattended" means nobody can answer: `mag run`, an automation run and a subagent.

| ID | Requirement | Test |
|---|---|---|
| R1 | A search pattern and `include` filter are always operands: no value of either is read as an option by any search backend. | Each backend receives patterns starting with `-`, including one naming a preprocessor program: it searches for the text and starts no other program. |
| R2 | `grep` returns matching lines as `path:line: text`, capped in line count and line length with a truncation notice, the same with and without ripgrep. `glob` keeps returning paths. | Fixture tree on both backends; caps at and over the limit. |
| R3 | `grep` and `glob` return nothing from a file the gate would not let this agent read unasked in the current context: a `deny` or `ask` read rule (`.env` forms), a protected path, or a link that resolves to one or outside the searched folder. `bypass` includes what `ask` covers, never `deny` or protected. The result says how many files were left out, not their content. | Matrix over `.env`, `.env.example`, a protected file, a state and a project deny, a link, `include="*.env"`, in the three permission modes. |
| R4 | One product-owned default set serves the Canvas, `mag tui`, `mag run` and `mag acp`: `terminal`, `file_editor`, `task_tracker`, `glob`, `grep`, `webfetch`, plus `websearch`, `pregunta` and `execute` under R5 to R7. The planner keeps its set. A resumed conversation keeps the tools it was created with. | Each entry's built agent lists exactly the set. |
| R5 | `websearch` is offered only when search is enabled and the configured provider can answer: its key is present, or the user's own configuration names a provider that needs none. A default install sends no query anywhere. A project cannot name the provider. | Offered/not offered for: no key, key, user-named keyless provider, `enabled=false`, project-named provider. |
| R6 | `pregunta` is not offered to an unattended run nor to `mag acp`, and a call that still reaches it there (resumed conversation, a definition naming it, a call from inside `execute`) returns an error at once, without entering the tray. Attended Canvas and `mag tui` keep the current expiry and never answer for the user. | Each case returns without sleeping; the attended case still asks and receives the option. |
| R7 | `execute` is offered only when `node` is on PATH. | Built set with and without `node`. |
| R8 | The user narrows the set with the definition's `tools` (now also honoured by server conversations), `mag run --tools` and `mag tui --tools`. A flag keeps the intersection with the definition. Names outside the default set cannot be added by these; an unknown name, or an empty result, is refused with its reason. A definition declared only by a project, and any project layer, only removes tools. | Per entry: narrowing, flag plus definition, unknown name, empty result, project widening attempt. |
| R9 | No subagent gets a tool it does not get today: without declared `tools` it keeps `terminal`, `file_editor`, `task_tracker`; `explore` keeps its six. | Child tool lists equal the current ones for `general`, `explore` and a user definition. |
| R10 | `file_editor create` replaces an existing file only if this conversation viewed it whole (or created it) and its content has not changed since. Otherwise it refuses and says to read it. A ranged or truncated view does not count; the record is not restored after a restart. `undo_edit` returns the previous content. No vendor file changes. | Unread, ranged, read, changed after read, other conversation, restart, undo. |
| R11 | Every call of every tool above passes the gate as in the table below, and the `plan` execution stays read-only. | Gate matrix per tool, mode, execution and attended/unattended; a `deny` rule by tool name removes each one in every mode. |

## Security effect of each new default

The gate's rules do not change. "Asks" becomes a refusal when unattended.

| Tool | `preguntar` | `automatico` | `bypass` | `plan` | Network |
|---|---|---|---|---|---|
| `grep`, `glob` | with `path`: the read rules; without: asks | runs | runs | runs | none; R3 bounds what is read |
| `webfetch` | asks unless an allow rule | **runs unasked** | runs | runs | GET to the URL the model writes; no credential sent; private and metadata addresses refused |
| `websearch` | asks unless an allow rule | asks if the declared risk is high or unknown | runs | refused (except `explore`) | the query to the configured provider |
| `pregunta` | runs under `build`/`plan` (their allow rule), else asks first | runs | runs | runs | none |
| `execute` | asks once per script | asks if the declared risk is high or unknown | runs | refused | each inner call is gated as its own tool; an inner call that would ask is refused. `fetch` follows the `webfetch` rules. The Node child is not a security sandbox |
| `create` over a read file | asks (`edit`) | asks if the declared risk is high or unknown | runs | refused | none |

`mag run` turns a stored `preguntar` into `automatico`, so an unattended run fetches pages without asking.

## Problems this spec closes

None recorded. R1 closes a fault found while specifying it: today `grep` passes the pattern where the search program can take it as an option.

## Out of scope

- PDF pages, notebooks, free-text answers, relaying questions through ACP, a new search provider.
- Subagents obeying the restrictions of their caller (its own queued change).
- `apply_patch`, `image_gen`, the browser and the delegation tools: offered as today.

## Final validation

Pending.
