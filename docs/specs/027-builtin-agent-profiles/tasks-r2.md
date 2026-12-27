# Tasks r2 · Spec 027 · Built-in agent profiles and maintenance consumers

- **Status:** not started; it waits for the answers under "Ambiguities"
- **Spec:** `spec.md`, revision r2 (R7–R9 and the r2 half of R10); design in `design.md`
- **Developer:** one; the three tasks share the resolver
- **Branch:** `feat/025-027-agents`, on top of r1; the worktree is assigned with the task
- **Audit after this revision:** final

## Dependencies

- r1 of this spec and spec 026 (r1, r2 and its audit fixes) are on the same branch.
- The credential fix of spec 026 (R10) is on the same branch: a model has a reference to the agent whose
  `request` overlay its calls carry, and the values join the call as it leaves. T2 and T3 give each
  maintenance model its own reference and never put a value in it.
- The questions under "Ambiguities" are answered before the task they name starts.

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | The three hidden profiles and their resolver: catalog with the maintenance mark, exclusion from everything public, override found in the raw layers, version bump | `src/multiagentg/domain/agent_profiles.py`; `src/multiagentg/infrastructure/agent_server/maintenance.py` (new, infrastructure layer), `mag_api.py`, `gate_ejecucion.py`, `headless.py`, `subagentes.py`; `tests/multiagentg/test_agent_maintenance.py` (new), `test_builtin_agents.py`, `test_agentes.py`, `test_subagent_registry.py`; `docs/guides/agents.md`, `docs/architecture/layers.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R7 | test-driven-development, work-unit-commits | pending | — |
| T2 | Condensation: one adapter over the condenser of the agent, `compaction` by request and `summary` on its own, usage ids, retries as they are, version bump | `src/multiagentg/infrastructure/agent_server/maintenance.py`, `agent_server.py`, `llm_agente.py`, `callers.py`, `subagentes.py`; `tests/multiagentg/test_agent_maintenance.py`, `test_vendor_compactacion.py`, `test_vendor_uso_por_conversacion.py`; `docs/guides/agents.md`; the eight release surfaces of T1 | Auth or security, Dependencies, Cross-cutting configuration | R8, R9 | test-driven-development, work-unit-commits | pending | — |
| T3 | Titles: automatic and explicit resolve `title`, precedence, one attempt, usage id with a fresh model each time, version bump | `src/multiagentg/infrastructure/agent_server/maintenance.py`, `agent_server.py`; `tests/multiagentg/test_agent_maintenance.py`; `docs/guides/agents.md`; the eight release surfaces of T1 | Auth or security, Dependencies, Cross-cutting configuration | R8, R9, R10 | test-driven-development, work-unit-commits | pending | — |
| T4 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | R7–R10 | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1, T2, T3. Each is one commit with its tests, guide section and own version bump: the next free version above `origin/main` and every open branch and PR, `uv.lock` regenerated, installer BOM preserved.

## Acceptance criteria

### T1
1. The catalog gives seven ids. `compaction`, `title` and `summary` are primary, `permission = "preguntar"`, on the current default brain, with no model, and marked as maintenance.
2. None of the three appears in a listing, the interactive discovery, the primary or subagent selection, the `subagent` and `task` catalogs or `POST /api/sub-agents`. Selecting one is refused in `PUT /api/prefs`, at the start of a conversation, in `mag run --agent` and as a subagent, before any model work, whether or not the user redeclares it.
3. `title` and `summary` deny every action; `compaction` keeps the base rules.
4. The resolver accepts only the three ids. Without a user declaration it answers with the model of the conversation. A declaration in the state or in the project is an override even if it changes only `request` or the rules. It is found in the raw layers, never by comparing the merged values.
5. The resolver reads the declaration in force where the conversation works, each time, and calls no provider.

### T2
1. A requested condensation runs on `compaction` and a rolling one on `summary`, in the synchronous and asynchronous paths and in every retry of a hard reset. The agent's model and the shared condenser are not changed.
2. A missing override, or one that fails to load, validate or resolve, gives the conversation's model. With no usable condenser, the manual request gives the error of today and the rolling one follows its path of today.
3. A soft condensation that is not available returns the view, with no event and no retry. A hard one that keeps failing at the provider makes one attempt and then the configured retries: six calls by default.
4. The usage ids are `compaction` and `summary`, each on its own clone with metrics of its own. The assertion on `condenser` in `test_vendor_uso_por_conversacion.py` becomes one on `summary`.
5. Each call carries the overlay of the profile that makes it and no other's, with sentinels in a header and in a string of the body. No sentinel is on disk after a condensation, a failed one or a restart.

### T3
1. The automatic title resolves the configured legacy profile, then the override of `title`, then the agent's model. An explicit one takes the model given to the call in the last place, before the agent's. With no model the title is the message cut, with no provider call.
2. A model that was resolved gets one attempt. A provider error never tries the next candidate: the automatic path reports it once in the interface and cuts the message, and the explicit path cuts the message and reports nothing.
3. An empty or reasoning-only answer is logged and cut, as today.
4. The usage id is `title` in both. Two explicit titles with the override's model changed between them call each model once, and the metrics of `title` go on from the first.
5. No text of a prompt changes and no second request is made.

## Exploration

- `domain/agent_profiles.py:34` is the table of axes, `:78` the rules, `:101` `BUILTIN_IDS` and `:107` `is_builtin`, which today means "any shipped profile".
- `mag_api.py`: `_builtin_tables` seeds, `_agentes_de_las_capas` merges and keeps no trace of which layer declared an id, and `eligible_agent` and `check_primary_selection` are where a selection is refused.
- `vendor/openhands/sdk/context/condenser/base.py:159-198` and `:200-240` decide soft, hard and reset; `llm_summarizing_condenser.py` calls `self.llm` in two places, one per path, and copies the model once more when it streams.
- `vendor/openhands/sdk/agent/agent.py:689` and `:894` call the condenser from the agent's step, and `local_conversation.py:2943-2990` turns a manual request into one step.
- `vendor/openhands/agent_server/conversation_service.py:2681-2740` is the automatic title; `event_service.py:1841-1865` is the explicit one, which prefers the model registered under the same usage id to the one it is given.
- `subagentes.py` `_wrap_calls` says who acts only during a step. A title is made outside one, so its call to our own `/v1` has no ticket today. A condensation is made inside one, so its ticket is the conversation's agent's.
- `request_overlay.py` resolves a reference with `eligible_agent`, which T1 makes refuse these three ids: the resolver of T1 has to be the one it asks for them.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_agent_maintenance.py tests/multiagentg/test_builtin_agents.py tests/multiagentg/test_vendor_compactacion.py tests/multiagentg/test_vendor_uso_por_conversacion.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agentes.py tests/multiagentg/test_agentes_extension.py tests/multiagentg/test_gate_ejecucion.py tests/multiagentg/test_headless_run.py tests/multiagentg/test_subagent_registry.py tests/multiagentg/test_subagent_calls.py tests/multiagentg/test_overlay_at_rest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/multiagentg/test_cotas_de_tiempo.py tests/multiagentg/test_lectura_de_subprocesos.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone:

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `maintenance.py`, `gate_ejecucion.py`, `callers.py` | Refusal of the three ids on every selection path; overlay sentinels per consumer and in the state folder |
| API contract | agent listings and `POST /api/sub-agents` | Listing and shape tests |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite or real provider traffic; the brain is a local HTTP server.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 (r2) | Seven ids, `preguntar` in all, default brain changes |
| R7 | Absence from every public surface, refused selection, deny-all, `compaction` on the base rules, internal resolution |
| R8 | Consumer of each profile, both paths and every retry, override matrix (built-in, state, project, model, request or rules only), title precedence |
| R9 | Three usage ids, metrics that are reset and go on, no registry substitution, sentinels, soft and hard, six calls |
| R10 (r2) | Focused suites with zero skips, version/lock, layers, guide |

## Ambiguities

The text does not settle these. None is decided here; each names the task it blocks.

1. **Who pays (T2, T3).** Spec 026 R9 charges a subagent's calls, "its summarizer's included", to that subagent, and a primary's to the agent in force. R9 here fixes only the usage ids. Does the monthly budget of a condensation or a title belong to the agent of the conversation or to the maintenance profile?
2. **Condensing inside a subagent (T2).** Does the `summary` override also govern the condenser of a child, or does a child keep its own brain for everything, as spec 026 R6 says ("the child condenser never retains the parent brain")?
3. **Whose overlay goes with the default model (T2, T3).** Without an override the conversation's model is used. Its reference is to the conversation's agent, so that agent's overlay would go with the call. R9 speaks only of the "built-in request overlays".
4. **An override that stops resolving (T2, T3).** R8 falls back to the conversation's model. Spec 026 R10 refuses a call whose declared agent is gone, so as not to call with less than was declared. For a maintenance override with a `request`, which of the two rules wins?
5. **The explicit title has no caller (T3).** Nothing in the server's routes or in the interface calls `generate_conversation_title`; only its service method exists. Is testing the service enough, or was a route expected?
6. **`disabled` on a maintenance id (T1).** A user may write `disabled = true` on `title`. It may mean "no title from a model", or an override that does not resolve, and so the conversation's model.
7. **Which fields of an override count (T1).** `mode`, `execution`, `tools`, `steps` and `hidden = false` have no effect on a call that uses no tools. Are they accepted in silence, or refused?
8. **What the deny-all of `title` and `summary` is checked against (T1).** Neither makes tool calls, so the rules decide nothing at run time. The test can only read the catalog.
9. **A profile of the user with one of the three names (T1).** Until this revision `title`, `summary` and `compaction` are free, and a user may have a working agent with that name. It becomes an override, stops being selectable, and is refused if its brain is not the default one. Is a warning wanted?

## Open problems folded in

None related: P-124 is the aggregate parity tracker and this revision does not delete it.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-27 · Tasks r2 written from the approved spec and the code of r1. Not started.
