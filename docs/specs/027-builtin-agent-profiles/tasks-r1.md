# Tasks r1 · Spec 027 · Built-in agent profiles and maintenance consumers

- **Status:** open
- **Spec:** `spec.md`, revision r1 (R1–R6 and the r1 half of R10); design in `design.md`
- **Developer:** one; the three tasks share the catalog, the loader and the gate
- **Branch:** `feat/027-builtin-agent-profiles`, base `origin/main` after **spec 026 (r1 and r2)** is merged (SHA recorded at assignment), worktree `.claude/worktrees/builtin-agent-profiles`
- **Audit after this revision:** final

## Dependencies

- Spec 026 merged: invocation and execution axes, listings, the live bridge and child identity. Without it no task starts.
- Spec 015 (`websearch`, PR #147) and `fix/sesion-reinicio-pc` are already on `main`.

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Catalog of the four visible built-ins (`preguntar`), seeding before user layers, implicit build/plan selection, listings, version bump | `src/multiagentg/domain/agent_profiles.py` (new); `src/multiagentg/infrastructure/agent_server/mag_api.py`, `gate_ejecucion.py`, `headless.py`; `tests/multiagentg/test_builtin_agents.py` (new), `test_agentes.py`, `test_agentes_extension.py`, `test_gate_ejecucion.py`, `test_headless_run.py`, `test_capa_proyecto.py`, `test_doctor_config.py`; `docs/guides/agents.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R2, R6 | test-driven-development, work-unit-commits | done | `76be0deb` |
| T2 | Build, general and explore policies: action identities, env rules that ask, deny-all, parent-side `subagent` check, explore-only websearch, version bump | `src/multiagentg/domain/agent_profiles.py`, `domain/risk/reglas.py`; `src/multiagentg/application/command_gate.py`; `src/multiagentg/infrastructure/agent_server/gate_ejecucion.py`, `mag_api.py`, `websearch_body.py`, `subagentes.py`; `tests/multiagentg/test_builtin_agents.py`, `test_command_gate.py`, `test_risk_reglas.py`, `test_gate_ejecucion.py`, `test_gate_webfetch.py`, `test_websearch_tool.py`, `test_subagent_registry.py`; `docs/guides/agents.md`; the eight release surfaces of T1 | Auth or security, Dependencies, Cross-cutting configuration | R3, R5 | test-driven-development, work-unit-commits | done | `02472b89` |
| T3 | Plan profile: state-plan edit exception and the plan instruction on the three construction paths, version bump | `src/multiagentg/domain/agent_profiles.py`; `src/multiagentg/application/command_gate.py`; `src/multiagentg/infrastructure/agent_server/gate_ejecucion.py`, `headless.py`, `subagentes.py`; `tests/multiagentg/test_builtin_agents.py`, `test_command_gate.py`, `test_gate_ejecucion.py`, `test_headless_run.py`, `test_subagent_registry.py`; `docs/guides/agents.md`; the eight release surfaces of T1 | Auth or security, Dependencies, Cross-cutting configuration | R4 | test-driven-development, work-unit-commits | done | this file's commit |
| T4 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | R1–R6, R10 | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1, T2, T3. Each is one commit with its tests, guide section and own version bump: the next free version above `origin/main` and every open branch and PR, `uv.lock` regenerated, installer BOM preserved.

## Acceptance criteria

### T1
1. The catalog gives exactly `build` (primary/build), `plan` (primary/plan), `general` (subagent/build) and `explore` (subagent/plan), each with `permission = "preguntar"`, the current default brain, no model; no `scout`. The hidden three arrive with r2.
2. Same-id override: scalars replace, `request` merges, rules append; a different brain is refused, including the former default after the default changes.
3. With no `agent.definition`, the gate and headless use `build` or `plan` by global execution, with the global permission mode; an explicit built-in uses the fused permission; a custom agent governs alone.
4. Without a loadable brain registry nothing is seeded and existing behaviour and errors are unchanged.
5. Built-ins appear only in their eligible listings; `guardar_agentes` persists no built-in it was not given.

### T2
1. The catalog emits `pregunta`, `bash`, `external_directory`, `websearch.use`, `subagent`; effective rules are the base rules followed by the built-in's, then the user's same-id rules.
2. Env forms, with no declared rules: `.env` and `.env.*` confirm in `preguntar` and `automatico`, run in `bypass`; `.env.example` is allowed; protected state secrets are denied in every mode. Same results for shell read operands.
3. A `*` deny rule matches every action, including one without a resource; `*` in `allow` or `ask` matches nothing; `finish` and `think` still work.
4. `explore` can only use `bash` (read-only), `read`, `glob`, `grep`, `webfetch`, `websearch.use` and `external_directory`; an MCP tool, an edit, `subagent` and an unknown tool are denied.
5. `explore` searches from a plan-execution child at both the action gate and the tool body; no other plan agent gains it; `webfetch` is unchanged.
6. `general` and `explore` are refused a nested subagent before any vendor factory call, and `general` cannot ask a question.
7. A `deny` declared in the state `permisos.toml`, the project `.mag/permisos.toml` or a same-id declaration still denies under all four built-ins, implicit and explicit, in `preguntar`, `automatico` and `bypass` (with a `NeverConfirm` conversation): env read by file tool and by shell, edit, external path and a `bash` command. A state `deny` survives a project list that omits it.

### T3
1. Only the fused built-in `plan` edits strictly inside the resolved `<state>/plan/`; project, parent, sibling and lookalike paths, shell writes and other plan agents are refused; `pre_tool=deny`, protected paths and a later same-id user deny still win.
2. The refusal text names the resolved directory.
3. The instruction of the spec, with the same resolved directory, is appended for the built-in `plan` on server, headless and subagent construction; custom agents and vendor files are untouched; no extra provider call.

## Exploration

- `mag_api.py:948-1007` loads, fuses and lists; `:842-851` turns a missing brain registry into an error; `:658-681` is `leer_permisos`.
- `brain_profiles/profiles.py:63-90` gives `default_profile` and raises without it.
- `gate_ejecucion.py:183-262` uses only the definition's rules when one is selected; `_recursos_de` gives no resource to `planning_file_editor`, so the interface planner's `PLAN.md` writes are unaffected.
- `domain/risk/reglas.py:64-110` holds the default env denies and matches the tool name exactly.
- `command_gate.py:610-705` decides shell commands and `:718-815` other actions; plan refusal precedes rules.
- `websearch_body.py:159-182` re-reads the gate by directory for its deny check.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_builtin_agents.py tests/multiagentg/test_agentes.py tests/multiagentg/test_agentes_extension.py tests/multiagentg/test_command_gate.py tests/multiagentg/test_gate_ejecucion.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_risk_reglas.py tests/multiagentg/test_reglas.py tests/multiagentg/test_gate_webfetch.py tests/multiagentg/test_websearch_tool.py tests/multiagentg/test_capa_proyecto.py tests/multiagentg/test_doctor_config.py tests/multiagentg/test_headless_run.py tests/multiagentg/test_subagent_registry.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone:

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `command_gate.py`, `reglas.py`, `gate_ejecucion.py`, `websearch_body.py` | Policy matrix in the three permission modes; protected-secret and no-widening probes |
| API contract | agent listings | Listing and shape tests |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite or real provider traffic. Spec 019 is merged, so the CI full suite must report zero skipped tests.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Catalog, permission, default brain changes, fusion, absent brain registry, no scout |
| R2 | Implicit against explicit selection, server and headless parity, same-id overrides |
| R3 | Rule order, env matrix, identities, parent-side `subagent` denial |
| R4 | Plan subtree, ordering, external boundary, shell forms, composed instruction |
| R5 | Closed explore set, general denials, websearch exception, no generic-plan widening |
| R6 | Listings, fallbacks, explicit and already-selected agents preserved |
| R10 (r1) | Focused suites with zero skips, version/lock, layers, guide |

## Open problems folded in

None related: P-124 is the aggregate parity tracker and this revision does not delete it.

## Spec problems

- `explore` "allows" `glob` and `grep`, but the gate gave a search that names no folder no resource, so
  under `preguntar` there was nothing for the rule to waive and a child was refused. Such a search now
  carries its own name (`glob`, `grep`) and its pattern.
- The catalog declares the `tools` of `explore` (terminal, file editor, glob, grep, webfetch and
  websearch). The spec does not mention them, and with the ordinary set it could not search.
- `<state>/plan` is created when the instruction is composed: the file tool does not create the folder
  of a file, and the profile may write nowhere else.
- A `*` deny reaches a tool with no resource by its name, so a rule can now name such a tool
  (`task_tracker * deny`), which before matched nothing.

Limit of the existing gate, unchanged here: a `read` deny matches named paths and the operands of known reading commands, so a `grep` over a directory or a script that opens the file is not caught by it.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-1 (option A, `preguntar`); spec approved under ADR-0078; tasks r1 written, waiting for spec 026.
- 2026-12-26 · T1–T3 developed on `feat/025-027-agents` (6.2.340–6.2.342), cut from `migration/public`, together with
  spec 025. r2 has no tasks file and was not started.
