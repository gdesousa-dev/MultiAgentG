# Tasks r2 · Spec 026 · Agent invocation modes and subagent registry

- **Status:** open
- **Spec:** `spec.md`, revision r2 (R5–R8); design in `design.md`
- **Developer:** one; T1 and T2 share the gate and the model resolver, so they run in order
- **Branch:** `feat/026-agent-invocation-modes`, on top of r1, worktree `.claude/worktrees/invocation-modes`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Child identity at the gate and model resolution per kind of call: the three tags, the explicit subagent path, no confirmation for a child, tool bodies deciding for their caller, `modelo_de_agente(invocation=)`, version bump | `src/multiagentg/domain/agent_def.py`; `src/multiagentg/infrastructure/agent_server/mag_api.py`, `gate_ejecucion.py`, `websearch_body.py`, `codemode_body.py`, `imagegen_body.py`, `terminal_params.py`; `tests/multiagentg/test_subagent_identity.py` (new); `docs/guides/agents.md`; the eight release surfaces | Auth or security, Dependencies, Cross-cutting configuration | R6, R7 | test-driven-development, work-unit-commits | done | `c1daa194` |
| T2 | Factory bridge: registration, live catalog, per-call context, child construction, tags, resume identity, server mount, version bump | `src/multiagentg/infrastructure/agent_server/subagentes.py` (new, infrastructure layer), `agent_server.py`; `tests/multiagentg/test_subagent_registry.py` (new); `docs/guides/agents.md`, `docs/architecture/layers.md`; the eight release surfaces | Auth or security, API contract, Dependencies, Cross-cutting configuration | R5–R8 | test-driven-development, work-unit-commits | done | `fdb84439` |
| T3 | Which budget pays for a subagent's calls, added to the revision after T2 without a requirement; R9 states it (A026-07) | `src/multiagentg/infrastructure/agent_server/presupuesto.py`, `agent_server.py`, `subagentes.py`; `tests/multiagentg/test_subagent_registry.py`; `docs/guides/agents.md`, `monthly-budget.md` | Auth or security | R9 (b) | test-driven-development, work-unit-commits | done | `5ad2a35a` |
| T4 | Fixes of the audit of 2026-12-26: identity kept by the server, one ticket per call, the overlay through `/v1`, forks and the listing | `src/multiagentg/infrastructure/agent_server/callers.py` (new), `gate_ejecucion.py`, `subagentes.py`, `presupuesto.py`, `brain_gateway.py`; `application/brain_routing/transport.py`; `infrastructure/brain_profiles/litellm_transport.py`, `transporte_websocket.py`; `tests/multiagentg/test_subagent_calls.py` (new), `test_subagent_identity.py`, `test_subagent_registry.py`, `test_subagent_tool.py` | Auth or security, API contract | R3, R5–R7, R9 | test-driven-development, work-unit-commits | done | on `feat/025-027-agents` |
| T5 | No overlay value on disk: references in the stored models, resolution as each call leaves, refusals, cleaning of older conversations and of the stored provider errors, version bump | `src/multiagentg/infrastructure/agent_server/request_overlay.py` (new, infrastructure layer), `gate_ejecucion.py`, `subagentes.py`, `mag_api.py`, `llm_agente.py`, `headless.py`, `exportacion.py`, `guardia.py`; `domain/agent_def.py`; `application/brain_routing/transport.py`; `infrastructure/brain_profiles/litellm_transport.py`; `infrastructure/store/salud_sqlite.py`; `tests/multiagentg/test_overlay_at_rest.py` (new) and the suites of those modules; `docs/guides/agents.md`, `docs/architecture/layers.md`; the eight release surfaces | Auth or security, Dependencies, Cross-cutting configuration | R10 | test-driven-development, work-unit-commits | done | on `feat/025-027-agents` |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | R5–R8 | — | pending | — |

Order: T1, then T2. The gate reads the identity (T1) before anything writes it (T2), so no commit
runs a child under its parent's definition.

## Acceptance criteria

### T1
1. A conversation with none of `maginvocation`, `magagentid`, `magparentid` follows the primary path.
2. One that carries any of them is a child: all three must be valid, and it is decided with its own
   definition as a subagent. A missing or empty tag or another invocation value is denied before
   rules and hooks, and never runs as primary.
3. What the gate would ask to confirm is refused for a child, never approved on its own.
4. Every re-read of the gate from a tool body answers for the conversation that called the tool.
5. `modelo_de_agente` accepts `primary` or `subagent` only, and refuses unknown, disabled,
   wrong-mode and invalid input before any model is resolved.

### T2
1. Installing twice leaves one factory per name; a project-only id is callable from its project and
   nowhere else; the same id resolves to each project's own definition; removal, disablement and a
   mode change are refused after registration.
2. `None`, empty, `default` and the vendor's alias names run nothing unless literally declared; a
   declared id wins over a vendor entry of the same name.
3. The catalog and the `task` tool description offer only the visible eligible agents of the parent's
   directory, on each read.
4. The factory fails before definition, LLM or conversation without the parent's directory and
   destination; two parents never exchange project, overlay or credential.
5. A child is tagged at creation; a follow-up needs the same parent and the persisted agent id.
6. A real server run creates a child with its own brain, rules and tags.

## How it is verified

Level 1: the new test files, the r1 touched tests and importers, `ruff format --check`,
`ruff check`, `ty check --python-platform linux`, `mag capas --check`, the origin and version tests,
`uv lock --check`. The developer does not run the full suite or real provider traffic.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R5 | `test_subagent_registry.py`: registry, catalog, layers, removal, sibling project |
| R6 | `test_subagent_identity.py` (resolver vocabulary), `test_subagent_registry.py` (LLM fields, context, two parents) |
| R7 | `test_subagent_identity.py` (tags, gate), `test_subagent_registry.py` (creation tags, resume) |
| R8 | the server run of `test_subagent_registry.py`; version, lock and layer checks |
| R10 | `test_overlay_at_rest.py`; `test_agentes_extension.py` (what a call carries), `test_export_import.py`, `test_salud_persistida.py`, `test_subagent_calls.py` (the text of a failure) |

## Open problems folded in

None related.

## Spec problems

None yet.

## Deviations

Taken by the developer where the text did not settle a point; none is accepted by an audit yet.

- A subagent is never asked to confirm: the vendored task manager accepts a pending action on its own
  (no confirmation handler), so asking would approve it. What would ask is refused; with
  `permission = "preguntar"` a subagent only does what needs no confirmation.
- A declaration with no `tools` gets the headless run's set (`terminal`, `file_editor`,
  `task_tracker`).
- A server without a port of its own has the destination "direct" (the brain's profile, as for its
  primary agent); "absent" is a call outside the bridge's context, and it fails.
- A child inherits its parent's security analyzer: without it every action is rated unknown and
  `automatico` refuses all of them.
- The vendored `task` tool defaults `subagent_type` to `general-purpose`, so a follow-up that omits
  it cannot be told apart from one that names it; it is refused unless the child's agent is literally
  that. Spec 025 makes `agent` required.
- Nested calls fail closed because no destination is bound to a child's conversation; removing the
  delegation tools from a child stays with spec 025.
- By R4, the tool library's built-in subagents and the `.agents/` file agents no longer run through
  `task` unless `agents.toml` declares the name. Spec 027 brings the built-ins.

## Log

- 2026-12-26 · tasks r2 written from the approved spec and design.
- 2026-12-26 · Audit: 7 findings, fixed on `feat/025-027-agents`. A026-01 tags of the API are refused and prove
  nothing; A026-02 a continued child keeps the parent's limits; A026-03 a ticket for one call replaces the signed
  header; A026-04 `/v1` carries the overlay, a primary's too; A026-05 a fork passes the primary check; A026-06
  `POST /api/sub-agents` lists the agents that run; A026-07 R9 and T3 say which budget pays.
- 2026-12-27 · T5 and R10 added: the values of an overlay were stored in clear with each conversation.
