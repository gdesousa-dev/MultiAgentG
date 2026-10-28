# Spec 003 · Product parity

- **Status:** approved
- **Approval:** not recorded (pre-workflow)
- **Origin:** written on 2026-10-25 from `docs/superpowers/plans/2026-09-27-paridad-fase2.md`; nothing in it is new
- **Decisions:** ADR-0011 (items 1, 2 and 4 depend on the vendored agent server)

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-09-27 | the prioritized product backlog left after the re-verification of 2026-09-27, ten items | `tasks-r1.md` | open |
| r2 | — | as far as the owner approves: undo with a per-turn snapshot and redo (inventory item 41); per-path rules beyond `mag comando run` (item 42); format on save (item 43); the product scope backlog: `mag run`/`chat`, monkey test, GitHub tools, Docker runtime, skills isolation (including skills `!cmd` running with full privileges, if spec 006 r2's check confirms it), memory, LSP/TUI/ACP, cloud (item 44) | `tasks-r2.md` | not opened |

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
