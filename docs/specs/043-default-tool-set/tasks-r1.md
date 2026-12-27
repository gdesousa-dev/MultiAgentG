# Tasks r1 · Spec 043 · Default tool set of the agent

- **Status:** open
- **Spec:** `spec.md`, revision r1 (R1–R13)
- **Developer:** one; the tasks share the gate and the server mount
- **Branch:** `feat/043-default-tool-set`, base `origin/main` (`491f4b2c`), worktree `.claude/worktrees/dev-tools`
- **Audit after this revision:** final

## Tasks

Paths under `agent_server/` mean `src/multiagentg/infrastructure/agent_server/`.

| ID | Task | Files it touches | Zone | Requirements | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | Search: patterns as operands, matching lines, read-rule filter | product search wrapper in `agent_server/` (new), `gate_ejecucion.py`, `application/command_gate.py`; tests | Auth or security | R1–R3 | done | |
| T2 | Question never waits when unattended | `agent_server/pregunta_tool.py`, `gate_ejecucion.py`, `codemode_body.py`, `headless.py`, `acp_servidor.py`; tests | Auth or security | R6 | done | |
| T3 | One default set for every entry, `websearch`/`execute` conditions, subagent base pinned, ADR | `domain/` catalog (new), `agent_server/headless.py`, `agent_server.py`, `gate_ejecucion.py`, `subagentes.py`, `websearch_tool.py`, `vendor/agent-canvas/src/api/agent-server-adapter.ts`; tests; `docs/adr/`, `docs/guides/agents.md` | Auth or security, API contract | R4, R5, R7, R9, R11 | done | |
| T4 | Narrowing by definition, `mag run --tools`, `mag tui --tools` | `presentation/cli.py`, `agent_server/headless.py`, `tui_client.py`, `gate_ejecucion.py`; tests; guide | API contract, Cross-cutting configuration | R8 | done | |
| T5 | `create` over a file read in the conversation | product editor wrapper in `agent_server/` (new), mount in `agent_server.py`; tests; guide | Data safety | R10 | done | |
| T5b | Owner, 2026-12-27: `webfetch` in the set, `automatico` asks only for dangerous commands, the fixed list | `domain/commands/dangerous.py` (new), `application/command_gate.py`, `gate_ejecucion.py`; tests; spec, ADR, guide | Auth or security | R12, R13 | done | |
| T6 | Rounds 1 and 2: audits. **The auditor does it** | — | — | R1–R11 | pending | |

Order: T1 to T5. T1 and T2 go first: the set is widened only once both hold. One commit per task, with its tests, docs and version bump (8 surfaces plus locks, installer BOM preserved).

## Acceptance criteria

1. Each requirement's test is red before its task and green after, on Windows and Linux CI, with 0 skips; tests needing ripgrep or Node bring them or fake the lookup.
2. No test reaches a real network or provider.
3. The seven gates and `mag capas --check` pass; the origin gate passes over the new files.
4. No file under `vendor/openhands/` changes.

## Exploration

- Tool sets: `headless.py:92` (`TOOLS`, also imported by `subagentes.py:49` as the child's default), `agent-server-adapter.ts:140`, vendored profile default for `mag tui`.
- Gate: `gate_ejecucion.decidir_accion`, `command_gate.decidir_herramienta`; a search without `path` carries `(grep|glob, pattern)`.
- Search: `vendor/openhands/tools/grep/impl.py:229` builds the command; hidden files are skipped by default but `include` overrides it.
- Question: `pregunta_tool.py`, 300 s expiry; `mag tui` answers it (`tui.py:247`), ACP has no path for it.
- Server conversations take their tools from the request or the vendored profile; nothing applies a definition's `tools` there.

The Canvas needs no change for T3: the server completes a request that carries the three base tools.
