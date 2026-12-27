# The patch tool: one call, four operations, every path behind the `edit` permission

`apply_patch` is the agent's tool for editing files as a diff: one call can add,
update, move and delete files, and the whole call lives or dies behind the
execution gate. This guide says what one patch may carry, how it is governed and
what it refuses.

It is the same tool surface the vendored tree already names
(`vendor/openhands/tools/apply_patch/definition.py`), registered by this product
on the agent's single tool registry
(`src/multiagentg/infrastructure/agent_server/patch_tool.py`) and executed with
the product's own patch engine (`src/multiagentg/application/patching/`), which
computes the whole change before writing the first byte. The default tool set of
the canvas (`terminal`, `file_editor`, `task_tracker`) does not name it: a
conversation or a profile asks for `apply_patch` when it wants it, and the
registry answers.

## The format

```text
*** Begin Patch
*** Update File: src/app.py
@@
 unchanged line (a leading space)
-line that disappears
+line that takes its place
*** Add File: docs/new.md
+first line of the new file
+second line
*** Delete File: src/old.py
*** Update File: src/moved.py
*** Move to: src/renamed.py
*** End Patch
```

One header per file, followed by that file's hunks. Paths are relative to the
conversation's workspace and cannot leave it: an absolute path or a `..` that
escapes is refused. `*** Add File` needs the whole content of the new file, and a
move is the `*** Update File` header of the file followed by `*** Move to:` with
the destination — both paths, the source and the destination, count for the gate.

**A patch is atomic.** The text is parsed and every change is computed first: if
one hunk does not match, or one file is missing, or one path escapes the
workspace, the patch is refused with the reason and NOTHING is written —not even
the parts that were fine. A patch that cannot be applied never leaves a file
half-done. If the disk fails in the middle, what was done is undone, and the error
says so or names what could not be put back.

**One section per file.** Two sections cannot touch the same file, as source or as
destination: a swap (`a` to `b` and `b` to `a`) or a chain of moves takes several
patches. On Windows, names it does not keep (`NUL`, `x.`, `x:stream`) are refused.
Line ends stay as the file has them, CRLF included.

## How it is governed

A patch is not one generic action: the execution gate
(`src/multiagentg/infrastructure/agent_server/gate_ejecucion.py`) reads every
header of the patch and presents each path to the decision as an `edit` of that
file, the same identity the file editor uses. From there the rules that already
exist apply unchanged:

| Rule of `permisos.toml` | What it does to a patch |
|---|---|
| `edit prod/* deny` | The whole patch is denied if ANY path it names matches —one denied file is enough (ADR 0051). |
| `edit src/* allow` | A patch whose every path matches is dispensed from the confirmation of `preguntar` (unless the risk is high). A patch with even one path outside that rule asks again. |
| no rule | The mode decides: `preguntar` asks, `automatico` and `bypass` let it through, `plan` never writes. |

The gate takes the paths from the engine itself (`patch_paths`), so what it judges
is, letter by letter, what would be written. A path with white space around it or
with a control character inside is refused, and so is a patch with CRLF line ends.

### One file, many names

The same rules reach a file however a tool spells it: the file editor, `grep`,
`glob` and `apply_patch` share one reading (`formas_canonicas` in
`src/multiagentg/application/gate_rutas.py`), and commands use it too.

- `./x`, `a/../x`, `.\x` and the absolute path are `x`, in the path and in the
  pattern of the rule. An `allow` on `src/*` does not reach `src/../x`.
- Windows opens `x` for `x.`, `x `, `x::$DATA`, `C:x` and `\\?\C:\dir\x`. On Linux
  those are files of their own. The gate judges both readings, the literal name
  and the one Windows would open, and the strictest decision wins on every system.
- A device of Windows (`NUL`, `CON`, `COM1.txt`…) is not a file: with a Windows
  working directory, editing one is denied in every mode.

Links are not followed: the gate never looks at the disk.

The confirmation, when there is one, travels the ONE tray of pending
confirmations with its single-use id and its five minutes, exactly like every
other confirmation of the product, and a denied patch reaches the agent as a
rejection that names the denied path.

A protected path —the state's `.env`, which holds the session token, and the
`/proc` routes that carry it too— cannot be touched by a patch in any mode, not
by writing it, not by deleting it and not by moving it away.

## Credentials

A patch text is read with the product's own rule
(`src/multiagentg/domain/secretos.py`) BEFORE anything is written: a provider key
or token in a known shape, an assignment (`api_key=…`, `token: …`), a URL with
credentials inside, or a path that holds credentials. The answer names the KIND
of credential it saw and never repeats the credential itself, and no file of that
patch is written.

After a write, the same formatter `mag formato` uses formats what the patch
changed —each written file inside the conversation's workspace, one by one,
silently— so an agent edit does not leave
the repository dirty (P-116).