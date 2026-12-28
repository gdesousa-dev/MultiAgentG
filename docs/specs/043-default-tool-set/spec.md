# Spec 043 · Default tool set of the agent

- **Status:** approved
- **Approval:** orchestrator, 2026-12-27 (with R5); R11 to R13 carry the owner's decisions of the same day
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
| R12 | In `automatico` a default tool asks only for an `ask` rule somebody wrote (files or an agent declaration), for the `pre_tool` hook and for R14. A command asks when its risk is high (classified, listed or declared by the model), and otherwise only for a written `ask` rule or the hook. An unknown risk asks for nothing, in any tool or command. Denials and `preguntar`, `bypass` and `plan` are unchanged. Tools outside the set (MCP, `apply_patch`, subagent calls) ask for a high risk or for a rule, never for an unknown one. | One case per source of confirmation: edit, external path, built-in env rule, risk, written rules, hook, deny. |
| R13 | A fixed list of dangerous commands, data in `domain/commands/dangerous.py` read over the gate's command parser, has high risk: asked in `automatico` even with an `allow` rule, refused where nobody can answer, run by `bypass`. It covers both shells: recursive or forced deletion; disk format, partition and raw writes; destructive git; elevation; shutdown and reboot; registry, service and scheduled task changes; recursive permission or owner changes; a download piped to an interpreter; publishing or deleting remote things; bulk infrastructure destroy. It is a safety net, not a sandbox: evasions are not chased. | A case per entry and harmless look-alikes. |
| R14 | In `automatico`, reading or changing a secret file (`*.env`, `*.env.*` but no `*.example`, `.gitcredentials`, `oh_secret_key`, `.git-credentials`, `.netrc`, `_netrc`, `.npmrc`, `.pypirc`, `.pgpass`, SSH private keys, `*.pem`, `*.key`, `*.p12`, `*.pfx`, and what is under `.ssh`, `.aws`, `.gnupg`, `.kube`, `.docker`) and writing outside the project ask: in the file tools, patches, searches (which leave the file out), commands that name it, Code Mode inner calls and subagents; refused where nobody can answer. The user answers once, always or no. Always is remembered per secret file or per folder (with what is below it; a root or a home directory only its own files), in the state's `permisos.toml`, which the agent cannot touch; it is listed and revoked in the tray, holds for subagents and never covers a dangerous command, which asks every time. A project cannot grant it. | Each route, both answers, revocation, a dangerous command, the protected file. |
| R15 | In `automatico` a command the user did not declare (a hook, a skill's inline command, an MCP server's launch and each of its tools) asks once, always or no. The user's own are those in their `hooks.json` and plugins, their skill files and their MCP settings (the same line or URL, variables with their values, and directory, exactly). Always is that command in that project (for a server, bound to a digest of that definition), kept like the grants of R14; a dangerous one asks every time. | Project and user hook, skill and server; a server tool; another project. |
| R16 | In `automatico` a Code Mode script asks every time, with no always: it is unsandboxed code. | `automatico` asks, `bypass` runs. |
| R17 | The checks of R14 start from the directory the terminal is in after an earlier `cd`, of a previous call or of the same batch. | Both cases. |

## Security effect of each new default

"Asks" becomes a refusal when unattended. A `deny` rule, a protected path and a written `ask` rule
hold in the three modes (`bypass` asks nothing).

| Tool | `preguntar` | `automatico` | `bypass` | `plan` | Network |
|---|---|---|---|---|---|
| `grep`, `glob` | with `path`: the read rules; without: asks | runs | runs | runs | none; R3 bounds what is read |
| `webfetch` | asks unless an allow rule | runs unasked | runs | runs | GET to the URL the model writes; no credential sent; private and metadata addresses refused |
| `websearch` | asks unless an allow rule | runs unasked | runs | refused (except `explore`) | the query to the configured provider |
| `pregunta` | runs under `build`/`plan` (their allow rule), else asks first | runs | runs | runs | none |
| `execute` | asks once per script | asks once per script (R16) | runs | refused | each inner call is gated as its own tool; an inner call that would ask is refused |
| `file_editor`, `create` over a read file | asks (`edit`) | runs unasked; R14 asks | runs | refused | none |
| `terminal` | asks | asks for high risk and the list of R13 | runs | low risk only | what the command does |

What `automatico` accepts, by the owner's decision: what nobody evaluated runs, `webfetch` can carry
what was read out in a URL, a file outside the project is read unasked, and the Node child of an
approved `execute` script is not a security sandbox. R14 to R17 are what still asks. It is a safety net: a
secret is recognised by its file name and a command by the words and targets it names.

What R15 to R17 do not see: a `cd` to a directory known only at run time, or in a terminal pool;
`deny` rules and protected paths, which still resolve from the workspace; a server or hook declared by
a user's agent definition or sent by a client (it asks, as a project's does); and an always for a
server, which binds its definition and project, not the contents of the files that line runs.

`mag run` turns a stored `preguntar` into `automatico`.

## Problems this spec closes

None recorded. R1 closes a fault found while specifying it: today `grep` passes the pattern where the search program can take it as an option.

## Out of scope

- PDF pages, notebooks, free-text answers, relaying questions through ACP, a new search provider.
- Subagents obeying the restrictions of their caller (its own queued change).
- `apply_patch`, `image_gen`, the browser and the delegation tools: offered as today.

## Final validation

Pending.
