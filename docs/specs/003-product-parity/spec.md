# Spec 003 · Product parity

- **Status:** approved
- **Approval:** not recorded (pre-workflow)
- **Origin:** written on 2026-10-25 from `docs/superpowers/plans/2026-09-27-paridad-fase2.md`; nothing in it is new
- **Decisions:** ADR-0011 (items 1, 2 and 4 depend on the vendored agent server)

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-09-27 | the prioritized product backlog left after the re-verification of 2026-09-27, ten items | `tasks-r1.md` | open |
| r2 | — | as far as the owner approves: undo with a per-turn snapshot and redo (inventory item 41); per-path rules beyond `mag comando run` (item 42); format on save (item 43); the product scope backlog: `mag run`/`chat`, monkey test, GitHub tools, Docker runtime, skills isolation (including skills `!cmd` running with full privileges, resolved in §Skills inline commands: the shell stays, the gate decides), memory, LSP/TUI/ACP, cloud (item 44) | `tasks-r2.md` | not opened |

## Why

The deep re-verification of 2026-09-27 (suite 541/9, gates green, live smoke test with `server_info` 200 and `/api/brains|modos|permisos|boveda` OK) left a prioritized list of what the product still lacked. What was already done is listed in the plan so that it is not repeated.

## Requirements

The backlog items of the plan, in its priority order, with the owner's decision gates they wait for.

| ID | Requirement |
|---|---|
| R1 | `/undo` with an action history. It needs a log of the agent's operations (vendor side); to decide: inside the vendor (wiring patch) or outside (tool proxy). Without it there is no redo. Large. |
| R2 | Rules per path: a layer of our own rules injected into the context (only a global `AGENTS.md` existed, and the vendor agent did not consume it). Medium. |
| R3 | Formatters on save: the loop verifies but nobody formats; `mag formato` per stack or a hook in the file server. Small. |
| R4 | Share with a link is impossible without a cloud (it contradicts local-first). The honest alternative: export a conversation to md/zip (the diagnostics zip exists; the conversation one needs the vendor's session keys). |
| R5 | ACP, IDE remotes, Go client: outside Windows-local-first; not done unless the product changes. |
| R6 | Third-party plugins and a public SDK: when there are third parties, not before. |
| R7 | SSO, teams, roles, billing: needs a backend with accounts; blocked by the product decision cloud yes/no. |
| R8 | Own model gateway: needs a backend with billing; the same gate as R7. |
| R9 | Tauri shell and a single window: a separate project (design approved in a separate spec); needs Rust, embedded Python and CI. |
| R10 | Personal/Free badges and mobile pairing: need a cloud account; discarded with the owner unless there is a cloud. |

Owner's decision gates (plan): cloud with accounts yes/no unlocks R4, R7, R8 and R10; Tauri now or later unlocks R9; vendor wiring patch or a surface of our own decides R1 and R2.

## Out of scope

What the plan lists as done, not to be repeated: the guided loop and its global skill, the provider registry with toggles, filtered failover, `/api/brains`, Manage models, unified Preferences, light mode and JSON themes, hooks with veto, projects and worktrees, shortcuts and the command menu, plan/build modes and ask/auto/bypass, granular rules, images in `/v1`, research (Tavily), local login and vault, GitHub device flow, custom commands and `/init`, the updater with notice, sidecar, log book, onboarding, shell-env, channels, deep links, drafts, prune, and `server_info` on both branches.

## Final validation

The plan states none.

## Skills inline commands: the shell stays, the gate decides (PC-08)

The 2026-10-26 architecture review found PC-08: the vendored agent server runs
skill content at render time through the shell with full process privileges
(`vendor/openhands/sdk/skills/execute.py:52-73`, `_execute_inline_command` with
`subprocess.run(command, shell=True, cwd=…, capture_output=True, timeout=…)`),
so any `` !`command` `` block in a skill's body runs as the product's user with
the only bounds being a 10 s timeout and a 50 KB output cap. The owner decided
on 2026-11-07 (spec 006 r2, `OWNER-DECISIONS-2026-11-07.md`, PC-08) that it is
resolved in r2 **without losing functionality** and that `shell=True` is **not
replaced mechanically**: pipes, redirections, expansion, variables, quoting and
Windows/Linux behaviour are measured first, and the fix may come from a gate,
isolation, an adapter or a structured API.

### What the skills really use (measured)

The skills the product ships are the public catalog of `@openhands/extensions`
(the origin named in `vendor/agent-canvas/src/manifests/public-skills-manifest.json`,
P-050). The exact version the manifest cites, `0.22.1`, was read from npm and its
64 catalog entries parsed with the vendor's own `_COMBINED_PATTERN` — the same
regex the server uses to decide what executes — and the same was done over the
281 `.md` files of the repository the server actually syncs
(`~/.openhands/cache/skills/public-skills`, `PUBLIC_SKILLS_REPO` at
`vendor/openhands/sdk/skills/skill.py:1138`) and the 33 locally installed ones
(`~/.agents/skills`):

- **0 executable `` !`cmd` `` blocks** in 64 catalog entries, 0 in the synced
  repository, 0 in the installed skills. The one textual occurrence of ``!` ``
  (`skills/openhands-automation/SKILL.md`) sits inside an inline code span and is
  preserved, not executed.
- **278 fenced shell blocks** in the same content, **188 with at least one shell
  feature** (76 pipes, 48 chains, 46 redirects, 77 variable expansions, 37
  command substitutions, 62 globs, 136 quotings). Skill bodies are written as
  shell, and the composed shapes are the norm: `env | grep -i 'bitbucket' || echo
  "no bitbucket token found"`, `PROJECT_ID=$(python3 -c "…")` and
  `KEY="${SESSION_API_KEY:-${OH_SESSION_API_KEYS_0:-}}"`.
- Skills from other sources reach the product as well — `service_install_skill`
  from a git URL, project skills (`.agents/skills/`), user and organization skills
  (`vendor/openhands/agent_server/skills_service.py`) — and those bodies are
  third-party text with no catalog of their own.

So the shell mechanism is unused by what ships today and is the shape skill
authors write. That is the opposite of a case for ripping it out: the shape
cannot be expressed as an argv list, and replacing it would break the skills
that compose commands while nothing needs it broken.

### Windows and Linux behaviour (measured on this workstation)

`shell=True` resolves to `cmd.exe /c "…"` on Windows and `/bin/sh -c "…"` on
Linux. The same text, run both ways, differs (`sh` measured from Git for
Windows, the only one present):

| Text | `cmd.exe /c` | `/bin/sh -c` |
|---|---|---|
| `echo hola` | `hola` | `hola` |
| `git log --oneline \| head -3` | error: `head` is not recognized | runs |
| `cat archivo` | error: `cat` is not recognized | prints the file |
| `echo "$HOME"` | `$HOME` (literal) | the home directory |
| `echo "$(git rev-parse …)"` | `$(…)` (literal) | the resolved commit |
| `echo hi 2>/dev/null` | error: the system cannot find the path | runs |
| `Get-Content archivo` | error: not recognized | runs on PowerShell, not on `sh` |
| `echo "a;b"` | `"a;b"` (quotes kept) | `a;b` (quotes removed) |
| `echo "%CD%"` | `C:\Users\…` (Windows expands it) | `%CD%` (literal) |

Two consequences. First, **portability is not a property of the text**: POSIX
shapes work only under `sh`, cmd shapes only under `cmd.exe`, and quoting — the
one thing that behaves almost alike — is not identical either. Second, the
vendor renders with `cmd.exe` here, so a POSIX-authored skill would fail at render
time with the gate's blessing; the composed shapes work only where `sh` exists.
Both are arguments for keeping one interpreter that the gate can inspect, not for
swapping in a second mechanism with a different grammar per platform.

### What the gate already covers

`_execute_inline_command` is wrapped before the vendor builds any process:
`src/multiagentg/infrastructure/agent_server/gate_superficies.py:185-204`
(`_envolver_skills`) calls `autorizar_comando(command, cwd, origen=ORIGEN_SKILL)`
(`gate_ejecucion.py:409-466`), which is the same decision the bash route uses
(`gate_ejecucion.py:469-483`, `_envolver_bash`). The decision is not a flag: it
is `decidir_comando` (`src/multiagentg/application/command_gate.py:456-561`),
which parses the command as a shell script (pipes, substitutions, redirections
included), classifies its risk, applies `permisos.toml` rules, the protected
paths of the state `.env` and of process memory, the `pre_tool` hook mode and the
agent mode (`plan` denies everything but LOW risk). With `preguntar` nothing runs
without confirmation; with `bypass` a `deny` rule still stops it; a skill that
would need confirmation behind a render never gets it — the block is replaced by
`[Error: comando de skill no ejecutado por la puerta: …]`, which is the
fail-closed side and the same one `ORIGEN_HOOK` uses. This was verified end to
end against the real vendor function
(`tests/multiagentg/test_vendor_superficies.py:262-283`) and in its parts
(`tests/multiagentg/test_gate_superficies.py:386-517`).

The one mode that does not ask is `bypass`, and that is the product's own
decision (`ask`/`auto`/`bypass`): in `bypass` a skill command runs with the
process's privileges unless a rule denies it. The residual hole is not
`shell=True` but the mode, and closing it would break every command surface the
same way.

### Decision

**`shell=True` stays, and the gate is the isolation.** The measurement gives no
reason to remove it (nothing ships that executes an inline command), a positive
reason to keep it (the shapes skills are written in cannot be an argv list) and a
covered surface (the gate decides every one of those commands before the process
exists). No file under `vendor/` changes, so `tests/multiagentg/test_vendor_manifiesto.py`
(`PARCHEADOS`) is untouched.

What is added is the proof of both halves, so neither can be lost later:
`tests/multiagentg/test_vendor_skills_inline.py` loads the vendored
`execute.py` from its file and checks, with the gate wrapped on top of it, that a
skill's pipeline and redirection still produce their output, that `preguntar`
stops it and writes nothing, and that a `deny` rule holds even in `bypass`. A
future mechanical substitution now turns a gate red instead of landing quietly.

### What is not covered

- Only Windows was measured (the workstation and the CI runner are Windows); the
  `/bin/sh` column above comes from Git for Windows's `sh`, not from a Linux run,
  so the Linux side is an inference from it rather than a measurement.
- The gap in the catalog is measured for `@openhands/extensions` only. A
  third-party skill installed later, from a git URL or from the project's
  `.agents/skills/`, can carry whatever its author wrote, and the gate — not the
  absence of `shell=True` — is what decides it.
- The timeout and the output cap (10 s, 50 KB) are the vendor's and are
  unchanged: a skill command may still spend that much of the product's CPU.
