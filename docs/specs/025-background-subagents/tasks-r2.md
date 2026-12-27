# Tasks r2 · Spec 025 · Background subagents and continuation

- **Status:** not started; it waits for the answers under "Ambiguities"
- **Spec:** `spec.md`, revision r2 (R6, R7 and the r2 half of R8, with "Exact atomic index schema and failure policy"); design in `design.md`
- **Developer:** one; T1, T2 and T3 share the index and the manager
- **Branch:** `feat/025-027-agents`, on top of r1; the worktree is assigned with the task
- **Audit after this revision:** final

## Dependencies

- r1 of this spec and spec 026 (r1, r2 and its audit fixes) are on the same branch.
- The credential fix of spec 026 (R10) is on the same branch: a child is stored with a reference to its
  agent, and opening it reads the declaration again. T2 relies on it and adds no second way to resolve a
  model.
- The questions under "Ambiguities" are answered before the task they name starts.

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | The index on its own: schema, strict reading, atomic writing, cleanup of what a dead writer left, version bump | `src/multiagentg/infrastructure/agent_server/subagent_index.py` (new, infrastructure layer); `tests/multiagentg/test_subagent_restore.py` (new); `docs/architecture/layers.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, Dependencies, Cross-cutting configuration | R6 | test-driven-development, work-unit-commits | pending | — |
| T2 | The manager keeps the index: `SubagentTaskStatus` and `SubagentTask`, a record before the first prompt, every change of state, what a failed write does, version bump | `src/multiagentg/infrastructure/agent_server/subagent_body.py`, `subagent_tool.py`, `subagent_index.py`; `tests/multiagentg/test_subagent_restore.py`, `test_subagent_background.py`, `test_subagent_tool.py`; the eight release surfaces of T1 | Auth or security, Dependencies, Cross-cutting configuration | R6, R7 | test-driven-development, work-unit-commits | pending | — |
| T3 | Continue after a restart: restored records, `interrupted`, the next task id, the answer of a parent that does not persist, a real server restarted, guide, version bump | `src/multiagentg/infrastructure/agent_server/subagent_body.py`, `subagent_tool.py`, `subagentes.py`; `tests/multiagentg/test_subagent_restore.py`, `test_subagent_tool.py`; `docs/guides/subagents.md`; the eight release surfaces of T1 | Auth or security, API contract, Dependencies, Cross-cutting configuration | R7, R8 | test-driven-development, work-unit-commits | pending | — |
| T4 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | R6–R8 | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1, T2, T3. Each is one commit with its tests and its own version bump: the next free version above `origin/main` and every open branch and PR, `uv.lock` regenerated, installer BOM preserved.

## Acceptance criteria

### T1
1. The document has exactly `version` (the integer `1`) and `tasks`; each task has exactly `task_id`, `session_id`, `agent`, `state`, `created_at` and `updated_at`, in the formats of the spec. A test compares the complete key sets and the format of every value.
2. A missing file is an empty registry. Invalid JSON, a document that is not an object, another `version` (`true` and `1.0` included), a repeated task or session id, a missing or extra key, and a value out of format each raise `SubagentIndexError` and leave the bytes of the file as they were.
3. A write goes to a temporary file of the same directory and replaces the index. Fault injection at the write, at the flush and at the replace leaves the last valid index readable.
4. What a dead writer left is removed, what a live one is writing is not, and the index itself never is.
5. `created_at` does not change after the first write; `updated_at` changes with every stored change of state.

### T2
1. A child has its `running` record on disk before its first prompt is sent and before any thread starts. When that write fails the conversation is closed with no `send_message` and no `run`, no record stays in memory, and the call answers with an error.
2. Each round stores the state it ends in. A later write that fails is reported as an error and never as durable, closes that child within the 10 seconds of R5, and no continuation is accepted until a complete valid index is written again.
3. `interrupted` is a value of `SubagentTaskStatus` and never reaches the vendored `TaskStatus`.
4. The index never contains a prompt, description, result, error, message, credential or token. Sentinels for each, the `request` overlay of the agent included, are looked for in the whole `subagents/` directory.
5. A parent that does not persist writes no index.
6. The r1 suites stay green: one round per child, one notice per background round, the join that does not deadlock, the bounded close.

### T3
1. After a restart, a follow-up with the `sessionID` and the same `agent` continues the same conversation: same UUID, the earlier events in its history, one new round. It passes the checks of r1 (original agent, `magagentid`, `magparentid`) before any factory, conversation or model work.
2. Restoring starts nothing: no thread, conversation, model call or notice, whatever the stored states were. A `running` record is restored as `interrupted`, and its record in memory has `conversation=None`.
3. The child runs with the declaration in force now. If its agent is gone, disabled, primary-only or declared for another brain, the follow-up is refused with the reason, and neither the parent's agent nor another one takes its place.
4. The next task id is above every restored one, and a restored child's cost is counted once in its parent's budget.
5. A parent that does not persist answers that continuing after a restart is not available, and an id it never had is an unknown id.
6. An invalid index refuses every `subagent` call of that conversation with its reason, new ones included, and the rest of the conversation works.
7. A server with a port of its own is stopped in the middle of a background round and started again, against a fake brain. The test proves 1 to 3 through the API, and that the brain received nothing between the start and the follow-up.
8. The guide replaces "after a restart it is not" with what a restart does.

## Exploration

- `vendor/openhands/tools/task/manager.py:129-139` sets the `subagents/` directory when the parent is attached, which is at the first call and not in the constructor; `:150-155` numbers tasks by how many are in memory; `:470-478` stores a child's cost in the parent as `task:<id>`; `:480` removes only the temporary directory of a parent that does not persist.
- `subagent_tool.py:101` is `SubagentTaskManager`: `create` (`:141`), `check` (`:145`), `reopen` (`:153`), `_allowance` (`:185`), `release` (`:249`) and `charge` (`:261`) are where a record changes.
- `subagent_body.py:194` is `SubagentRounds`: `_known` (`:243`) refuses what is not in memory, `_admit` (`:273`) precedes the thread and the first prompt, and `_finish` (`:359`) publishes the end of a round.
- `subagentes.py` has `persisted_tags` and `check_identity`, which read a child's identity without opening it.
- `sesion_viva.py:129-163` and `:206-226` are the atomic write and the cleanup of dead writers that the spec names; `_sigue_vivo` (`:318`) says whether a pid lives.
- `request_overlay.py` cleans the stored conversation of a child when it, or its parent, is opened; it finds the children on disk and does not read the index.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_subagent_restore.py tests/multiagentg/test_subagent_background.py tests/multiagentg/test_subagent_tool.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_subagent_registry.py tests/multiagentg/test_subagent_calls.py tests/multiagentg/test_subagent_identity.py tests/multiagentg/test_overlay_at_rest.py tests/multiagentg/test_agent_server_mount.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/multiagentg/test_cotas_de_tiempo.py tests/multiagentg/test_lectura_de_subprocesos.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone:

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `subagent_index.py`, `subagent_body.py`, `subagentes.py` | Sentinel search in the whole state folder; wrong-parent and wrong-agent follow-ups after a restart |
| API contract | the answers of the tool after a restart | Exact-key tests of r1, run again on a restored child |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite or real provider traffic; the brain is a local HTTP server.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R6 | Exact schema, every rejected document, atomic write under faults, cleanup, sentinels, no index without persistence |
| R7 | Four states, no side effects when restoring, same UUID and history, unknown parent, no persistence, next id |
| R8 (r2) | The real restart, r1 suites, version/lock, layers, zero skips |

## Ambiguities

The text does not settle these. None is decided here; each names the task it blocks.

1. **When the index is read (T3).** R7 says "on manager construction", but the manager learns its parent, and so its directory, at the first call. Reading it then means an invalid index, or an interrupted child, is known only once the model calls the tool.
2. **How anybody learns that a child was interrupted (T3).** R7 has it "reported as resumable" and R3 forbids an interrupted event. The tool has no listing, so a model whose history says `running` has no way to ask.
3. **What an orderly stop stores (T2).** Closing the conversation pauses its running children, and r1 ends that round as `error`. R7 describes `interrupted` only for a record found as `running`. Is a child stopped by a shutdown `error` or `interrupted`?
4. **The children of the `task` tool (T1, T2).** They are in the same `subagents/` directory under another manager, which also numbers from `task_00000001`. Are they in the index? If they are not, may the two number the same id? Both store their cost in the parent as `task:<id>`, so today the second one replaces the first in the parent's total.
5. **Where a terminal result is read again (T3).** R7 says terminal results "are read from child events". No call returns the result of a finished child without a new prompt, so nothing would use it.
6. **How continuation is accepted again after a failed write (T2).** It is refused "until a complete valid index has been rewritten", without saying who retries, or when.
7. **An invalid index and new children (T3).** It "permits no child work". Read literally, one damaged file leaves the conversation without new subagents for good, because the file must also stay untouched. Is there a way out other than deleting it by hand?
8. **Children older than the index (T3).** A missing index is an empty registry, so a child created by r1 is unknown although its conversation and its tags are on disk. Is that intended?
9. **Growth (T1).** No limit or expiry is given for the records of a long conversation.

## Open problems folded in

None related: P-124 is the aggregate parity tracker and this revision does not delete it.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-27 · Tasks r2 written from the approved spec and the code of r1. Not started.
