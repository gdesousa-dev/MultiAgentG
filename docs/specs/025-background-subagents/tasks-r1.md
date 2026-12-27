# Tasks r1 · Spec 025 · Background subagents and continuation

- **Status:** open
- **Spec:** `spec.md`, revision r1 (R1–R5 and the r1 half of R8); design in `design.md`
- **Developer:** one; T2 and T3 share the manager
- **Branch:** `feat/025-background-subagents`, base `origin/main` after **spec 026 (r1 and r2)** is merged (SHA recorded at assignment), worktree `.claude/worktrees/background-subagents`
- **Audit after this revision:** final

## Dependencies

- Spec 026 merged: invocation modes, `listar_subagentes`, the live factory bridge (`subagentes.py`) and the persisted child tags. Without it no task starts. `fix/sesion-reinicio-pc` is already on `main`.
- If spec 027 r1 has merged first, T2 reuses its parent-side `subagent` resource instead of adding a second mapping.

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Extract the environment notifier into one shared helper, move image generation to it, version bump | `src/multiagentg/infrastructure/agent_server/background_events.py` (new), `imagegen_body.py`; `tests/multiagentg/test_image_generation.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Dependencies, Cross-cutting configuration | R8 | test-driven-development, work-unit-commits | done | `c2137fc0` |
| T2 | `subagent` tool: schema, gate identity, create/resume/run, foreground, background, join-and-wait, parent event, guide, version bump | `src/multiagentg/infrastructure/agent_server/subagent_tool.py` (new), `subagent_body.py` (new), `background_events.py`, `subagentes.py`, `gate_ejecucion.py`, `agent_server.py`; `tests/multiagentg/test_subagent_tool.py` (new), `test_subagent_background.py` (new), `test_gate_ejecucion.py`, `test_agent_server_mount.py`; `docs/guides/subagents.md` (new); the eight release surfaces of T1 | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1–R4, R8 | test-driven-development, work-unit-commits | done | `48e3d35d` |
| T3 | Depth one at both stages and bounded manager close, version bump | `src/multiagentg/infrastructure/agent_server/subagent_body.py`, `subagentes.py`, `subagent_tool.py`; `tests/multiagentg/test_subagent_background.py`, `test_subagent_registry.py`; `docs/guides/subagents.md`; the eight release surfaces of T1 | Auth or security, Dependencies, Cross-cutting configuration | R5 | test-driven-development, work-unit-commits | done | this row's commit |
| T4 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | R1–R5, R8 | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1, T2, T3. Each is one commit with its tests and its own version bump: the next free version above `origin/main` and every open branch and PR, `uv.lock` regenerated, installer BOM preserved.

## Acceptance criteria

### T1
1. `imagegen_body._avisar` goes through the shared helper: no conversation gives no callback; the locked path receives exactly one environment, user-role `MessageEvent` with one unchanged `TextContent`; the fallback appends it once; neither path duplicates it.
2. The existing image-generation suites stay green.

### T2
1. The tool accepts `agent`, `description`, `prompt`, optional `sessionID`, `background` (default true); unknown fields and every malformed `sessionID` form fail before permission, factory, conversation, thread or model work.
2. The gate decides `("subagent", <agent id>)` before the child exists; a denial creates nothing; a caller in `plan` execution is refused.
3. Observations carry exactly the closed keys and combinations of the spec; a background round emits exactly one parent event with the five-key payload, redacted and capped at 4000 code points; a new or idle foreground round emits none.
4. `background=false` on a running child: one `send_message`, no second thread, the terminal observation returned directly, exactly one background event for the round and no waiter event.
5. That join completes while the parent holds its state lock; a follow-up racing the end of a round is run as an idle continuation and its prompt is processed.
6. A follow-up whose `agent` differs from the record or from `magagentid`, or with an unknown or wrong-parent `sessionID`, fails before any work.

### T3
1. No spec named `task_tool_set`, `subagent`, `task` or `delegate` reaches child construction; no final tool named `subagent`, `task` or `delegate` survives, including from a custom factory; `TaskToolSet.create` is never invoked for a removed spec.
2. Close rejects new work, pauses active children, closes idle ones and joins under one 10-second total deadline; a survivor raises `TimeoutError` naming its sessionIDs and keeps its registrations; a later close succeeds.

## Exploration

- `vendor/openhands/tools/task/manager.py:150-155` allocates ids, `:164-240` mixes create/resume with the blocking run, `:380-411` runs and evicts, `:480-496` closes without joining.
- `local_conversation.py:1825` accepts a message during a run; `:1889-1892` is `_on_event_with_state_lock`, which takes the state lock the parent's run loop holds during a tool call.
- `vendor/openhands/sdk/utils/async_executor.py:27` is `DEFAULT_CLOSE_TIMEOUT = 10.0`.
- `imagegen_body.py:270-308` is the notifier to extract; `guardia.py:203` is `_tapar`.
- `gate_ejecucion.py` maps each tool to a `(tool, input)` resource in `decidir_accion`; `agent_server.py` installs tools before the tolerance hook.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_subagent_tool.py tests/multiagentg/test_subagent_background.py tests/multiagentg/test_image_generation.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_vendor_imagegen.py tests/multiagentg/test_gate_ejecucion.py tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_subagent_registry.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone:

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `gate_ejecucion.py`, `subagent_body.py`, `subagentes.py` | Deny/ask/allow tests, redaction sentinels, depth-one probes |
| API contract | tool schema, observations, parent event | Exact-key tests and a vendored schema probe |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite or real provider traffic; children and factories are fakes.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Schema and defaults, fresh identity, immediate return, malformed `sessionID`, observation combinations |
| R2 | Primary-only refusal, deny/ask/allow, own brain and policy, no parent history |
| R3 | Exact payload, both event paths, truncation boundary, secrets, one event per round, join without a second event |
| R4 | Identity match, running follow-up both modes, idle resume, wrong/unknown ids, lock and race cases |
| R5 | Factory and final filtering, nested attempt, close order, uncooperative worker |
| R8 (r1) | Shared helper wiring, image-generation regressions, version/lock, layers, zero skips |

## Open problems folded in

None related: P-124 is the aggregate parity tracker and this revision does not delete it.

## Spec problems

- The bounded close came with T2 and its tests: the rounds of T2 cannot be mounted without an end. T3
  is the depth limit.
- The rounds are in `subagent_body.py` behind a port, and the `TaskManager` subclass in
  `subagent_tool.py`: the first loads and is tested without the vendor, as the other tool bodies are.
- "Under the manager's lock" is a lock per child: sending a prompt waits for the step of that child,
  and one lock for all would hold up every other child and the close.
- The vendored resume opens a conversation without the limits of the run. Both tools restore them,
  and a child's limit of money is what is left of its parent's.
- A background prompt that joins a foreground round is owed a notice, which the spec does not name:
  that round then writes its one notice, from a thread of its own.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-1 (option A, join and wait); spec approved under ADR-0078; tasks r1 written, waiting for spec 026.
- 2026-12-26 · T1–T3 developed on `feat/025-027-agents` (6.2.343–6.2.345), after spec 027 r1. r2 has no tasks file
  and was not started, so a child is not continued after a restart.
