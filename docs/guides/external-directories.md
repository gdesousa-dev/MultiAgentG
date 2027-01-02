# External directories and the external boundary

A conversation works inside its **workspace**, and the workspace is the project.
Inside it, the `read` and `edit` rules of `permisos.toml` decide, as always. A
path that **leaves** it is a different thing: it reaches what the project does
not govern, so the execution gate treats it with its own rule family,
`external_directory`, whose default is to **ask or deny — never to allow**
(`src/multiagentg/application/external_boundary.py`).

This guide covers the three things an owner needs: naming a directory or a git
repository, writing the rules of the family, and knowing exactly where a path
is decided.

## 1. Naming a local directory or a git repository

A **reference** of a conversation (P-127) is inert data: it grants nothing, and
it can carry a **name**, which is how the conversation points at a directory or
a repository without pasting its whole path.

```bash
curl -X POST .../api/conversations/<id>/references \
  -H "Authorization: Bearer <token>" \
  -d '{"target": "~/docs", "name": "docs", "note": "la documentación"}'
curl .../api/conversations/<id>/references/by-name/docs
```

- The target is a path (`kind: path`) or a URL (`kind: url`). A path target is
  stored **already expanded**: `~`, `$HOME`, `$env:HOME` and `%USERPROFILE%` are
  resolved with the same expansion the gate uses
  (`application/gate_rutas.py`, `forma_canonica`), because the stored path is
  the one the gate will decide on. The record also says whether the resolved
  path leaves the workspace (`outside`).
- A name is lowercase letters, digits, `-` and `_`, unique in the conversation,
  and case-insensitive on lookup. It is **not** an identifier (the id is
  `ref-N`) and it grants no permission.
- No target with credentials is stored: a path that holds them is refused with
  the reason `domain.secretos` gives (P-121), the same rule the memories and
  the MCP writes obey.

No route reads what a reference names. The answer of `by-name` is the record —
the path the directory resolved to. Reading it is an action of the agent, and
the execution gate decides it like every other action.

## 2. The `external_directory` rule family

Rules live in `permisos.toml` (or in the project's `.mag/permisos.toml`, which
governs with its whole list). The family is one more tool name next to `read`,
`edit` and `bash`; `mag_api` has no closed list of tool names, so a row with
this one is stored and read like any other.

The fastest way to add one is the command:

```bash
mag carpeta añadir ~/docs
```

It expands the path the way the gate expands it (`forma_canonica`), writes an
`allow` rule for the folder (`<ruta>/*`) into the user's `permisos.toml` —creating
the file if it does not exist, and keeping the rules already there— and says
what it wrote. Adding the same folder twice stores one rule. A system
`permisos.toml` is not edited: nothing the state holds would take effect then,
and the command says so instead of pretending.

```toml
# A named directory: allowed, and then the mode decides as inside the project.
[[reglas]]
herramienta = "external_directory"
patron = "~/docs/*"            # or $HOME/docs/*, or C:/Users/yo/docs/*
veredicto = "allow"

# Everything else that leaves the project: asked, which is also the default.
[[reglas]]
herramienta = "external_directory"
patron = "*"
veredicto = "ask"

# Something nobody should reach: denied in every mode, bypass included.
[[reglas]]
herramienta = "external_directory"
patron = "/etc/*"
veredicto = "deny"
```

The rules that make it work:

- **The default is `ask`.** Without a matching rule, a path outside the project
  asks for confirmation. It is never allowed by default, not even in `bypass`:
  the family is a security boundary, not a preference. The `read *` rule in
  `allow`, which is the product's own default, governs what is inside the
  project and says nothing about what leaves it.
- **The pattern is expanded like the path.** `~/docs/*`, `$HOME/docs/*` and the
  absolute path written by hand are the same rule, and all three match
  `~/docs/guia.txt`. The patterns are `fnmatch` patterns (`*`, `?`), the same
  semantics as in the other families: `*` matches across separators, so
  `~/docs/*` covers everything under the directory.
- **The last matching rule wins**, exactly as with `read`, `edit` and `bash`.
- **A deny wins over an allow of another operand**, and a protected path of the
  context (the `.env` of the state, `/proc/*/environ`…) is denied above
  everything, whatever this family says.

## 3. Where a path is decided

One decision function, the same one every execution goes through
(`application/command_gate.py`, wired in `pasar_por_la_puerta`):

| What names a path | Where the family is consulted |
|---|---|
| The file editor, `grep`, `glob`, `apply_patch` (a `(read\|edit, path)` resource) | `decidir_herramienta`, after the protected paths and above the `read`/`edit` rules |
| A command that reads or writes files (`cat`, `grep`, `cp`, `tee`, a redirection, `sed -i`…) | `decidir_comando`, on the same operands the `read`/`edit` rules already govern, and from each directory a `cd` moves to |
| MCP tools, the question tool, the web tool | Not here: they have no file path (an MCP identity is named by its own rules, P-042) |

The measured path is the canonical form: expanded (`~`, `$HOME`, `%USERPROFILE%`),
absolute against the working directory, and normalized. A path that is not yet
whole is measured by its certain preface (`~/docs/*/x` is measured as
`~/docs`), and an operand that is only a wildcard (`cat *`) by the directory it
expands from, because whatever the shell takes out of there falls under that
prefix. Without a workspace there is no project to compare against, and the
family decides nothing.

What an `allow` rule does **not** do: it does not skip the mode. With `preguntar`
the confirmation is still asked; what it does is let the path be governed by the
rules of the inside instead of by the boundary.

## 4. What this does not cover

- A command whose operand is only known when it runs (`cat $D/x`, a `python -c`
  that builds the path) is not seen by the gate, as before: the gate does not
  read minds, and the protected-path machinery is what covers the known shapes.
  A wildcard IS measured, by its certain preface; an operand that is only an
  unknown variable (`$D/x`) is not, because nothing about it is known.
- The workspace of a conversation is where its files live. Pointing the product
  at a directory outside it is either a named reference plus an
  `external_directory` rule, or a new conversation with that workspace.