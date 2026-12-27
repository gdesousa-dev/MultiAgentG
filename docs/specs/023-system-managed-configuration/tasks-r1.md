# Tasks r1 · Spec 023 · System and managed configuration

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; all three tasks share the source records and the managed-configuration error kind
- **Branch:** `feat/023-system-managed-configuration`, explicit base `origin/main` at `a4f2f0ce5cc263f701211c1909fabe405426e461`, worktree `.claude/worktrees/system-managed-configuration`
- **Audit after this revision:** none

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | System source discovery, source records and the system layer of prefs, hooks, permissions and agents | `src/multiagentg/infrastructure/managed_config.py` (new), `src/multiagentg/infrastructure/agent_server/mag_api.py`; `src/multiagentg/domain/config.py`; `docs/architecture/layers.md`; `tests/multiagentg/test_managed_config.py` (new), `test_b18_config_schema.py`, `test_agentes.py`, `test_agentes_extension.py`, `test_ajustes_config.py`, `test_media_topes_config.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1, R2, R4, R7 | test-driven-development, work-unit-commits | done | e742f890 |
| T2 | Auxiliary section readers and every policy consumer on the shared records, with fail-closed errors. After T1 | `src/multiagentg/infrastructure/agent_server/presupuesto.py`, `websearch_route.py`, `codemode_body.py`, `imagegen_body.py`, `entorno_servidor.py`, `media_limits.py`, `runtime_settings.py`, `gate_ejecucion.py`, `headless.py`; `src/multiagentg/presentation/tui.py`; `tests/multiagentg/test_managed_config.py`, `test_b34_presupuesto_mensual.py`, `test_websearch_prefs_layers.py`, `test_codemode_body.py`, `test_image_generation.py`, `test_media_topes_config.py`, `test_ajustes_config.py`, `test_b15_server_env.py`, `test_gate_ejecucion.py`, `test_headless_run.py`, `test_b31_tui_theme_keybinds.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, Dependencies, Cross-cutting configuration | R3, R7 | test-driven-development, work-unit-commits | done | f43ef9dd |
| T3 | `mag doctor --proyecto` source list, redaction by provenance and the two guides. After T2 | `src/multiagentg/presentation/cli.py`; `src/multiagentg/infrastructure/managed_config.py`; `tests/multiagentg/test_doctor_config.py`; `docs/guides/config-schema.md`, `docs/guides/managed-config.md` (new); `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, Dependencies, Cross-cutting configuration | R8, R9 | test-driven-development, work-unit-commits | done | aa2c8813 |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 → T2 → T3, strictly. Each commit bumps the next free patch (6.2.209 at the base) on all eight release surfaces and regenerates `uv.lock`. Forecast: about 1,400 written lines, above the indicative 400 per task in T1 and T2 because of the precedence and error matrix; no case is dropped to fit.

## Acceptance criteria

- **T1:** path resolution is pure and tested for Windows, Linux/POSIX and macOS roots, spaces, Unicode and a missing `%ProgramData%`; system wins per declared key over project and state; `.jsonc` fallback matches the existing rule; a system `recordadas` or any permissions key other than `reglas` is refused; a system deny survives a project allow; `brain` conflicts stay `AgentDefinitionError`; hooks merge per name with `_validar_hook`; known external sections are accepted and an unknown one refused; present-but-unreadable and corrupt system files fail closed for all four families; substitution applies only to schema-marked `prefs` keys; every writer touches only the state document; the published schema names the layers in order. State/project behavior with no system file is unchanged.
- **T2:** no function listed in R3 keeps its own two-file discovery; one fixture with projected and auxiliary sections is honored by both readers; each public consumer named in R3 raises the managed failure instead of returning a default; `leer_contexto` denies everything and `modo_de_hook` does not answer `ask`; the four extra swallow sites of `design.md` let the failure through; tool registration and the CORS-origin read do not turn it into a default; `recordadas` in a system file authorizes nothing.
- **T3:** doctor lists state, project and system sources in precedence order with status, prints exactly `managed: not applicable (macOS only)` on non-macOS without probing, renders `<hidden: substituted>` for every substituted value and never the non-credential sentinel, and writes nothing. The guides name every path, precedence, error and read-only rule, and mark the managed plist as delivered by r2.

## Exploration

- `mag_api.py`: `_leer_toml` (:113) swallows every `OSError`; `_aplicar` (:184) refuses sections outside `PREFS_DEFECTO`; `_capa_de_permisos` (:309) already accepts only `reglas`; `leer_prefs` (:328), `_sustituir_clave` (:425), `leer_recordadas` (:721), `leer_agentes` (:948).
- Own two-file readers: `presupuesto.py:106`, `codemode_body.py:169`, `imagegen_body.py:115`, `entorno_servidor.py:136`; `websearch_route.py:76` calls the first.
- `gate_ejecucion.py:183` and `:264` substitute defaults; `domain/config.py` `esquema` publishes two layers and `PRECEDENCIA`.
- `managed_config.py` is a new module: declare it in `docs/architecture/layers.md` and keep it free of imports from `agent_server` (R5, no cycle).
- Doctor: `cli.py` `_fuentes_de_directorio` and `_lineas_de_configuracion` (about :1200–:1390).

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest <the test files of the task> -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_gate_ejecucion.py tests/multiagentg/test_doctor.py tests/multiagentg/test_doctor_config.py tests/multiagentg/test_b18_config_schema.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `managed_config.py`, `mag_api.py`, `gate_ejecucion.py`, the auxiliary readers, doctor | Touched tests plus the `tests/multiagentg/test_gate_*.py` files; prove fail-closed gate and sentinel redaction |
| API contract | published schema in `domain/config.py`, `mag_api.py` | `test_b18_config_schema.py` and the preferences/agents route tests |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and the scripts they call | version/release fixture only | `test_release_manifest.py`, `test_version_unica.py`, suppressions grep |
| Cross-cutting configuration | configuration layers, product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

The developer does not run the full suite; CI is the suite of record. No test writes a real machine directory or needs elevation.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | `test_managed_config.py` path matrix |
| R2 | Per-file precedence, JSONC, unknown-key, `recordadas` refusal and no-write cases |
| R3 | Both readers on one fixture; each named consumer and the gate assert error/denial |
| R4 | Rule order, deny/allow, agent overlay and hook merge cases |
| R7 (r1 part) | `{env:}`/`{file:}` on a projected key, missing target, unreadable and corrupt system files, secret sentinel in logs |
| R8 (r1 part) | `test_doctor_config.py` source list, non-macOS no-probe, provenance redaction |
| R9 (r1 part) | Guides, eight-surface version tests, `uv lock --check`, zero skips |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-26 against the files above; no entry cites them.

## Spec problems

None yet.

## Deviations

Readings taken while developing, for the audit to accept or refuse:

1. **A declared agent does not loosen the system.** With `agent.definition` in force the gate uses the definition's rules and modes, not `permisos.toml`, so a project could define an agent that lifts a system deny (R4, R2). The system's `agent.mode = "plan"` and `agent.permission` cap the definition's, and the system's rules are evaluated next to the definition's, the stricter verdict winning (A023-02; first delivered with only the `deny` rules, appended). An `ask` rule of the system is confirmed also in the definition's `automatico` and `bypass`; without a definition it leaves the decision to the mode, as before. A rule that the system's own `agents.toml` gives an agent is part of the definition: it does not lift the system's `permisos.toml`.
2. **A lower layer that cannot be read keeps the system's values.** The existing degradation to defaults would also drop what the system declares; the fallbacks now use the defaults with the system layer over them (`prefs_de_reserva`), and a section model that refuses the merged values keeps the system's keys. Without a system file the behaviour is the previous one.
3. **The managed-configuration error is not a `MagApiError` nor a `ValueError`**, so no existing fallback can catch it; the routes answer it with `500` and the command line with exit 1.
4. **Server-section writers** (`mag server set`/`unset`) start from the state file only. They also read the folder they are given, which `entorno_servidor.leer` ignored before.
5. **The published schema already names `managed`**, as the design asks; r2 is what reads it. Until then `mag doctor` on macOS says it is not read by this version.
6. **Files beyond the table's list:** `application/command_gate.py` (the deny-everything mark of the context), `presentation/cli.py` in T2 (the refusal at the command line), a comment in `infrastructure/cerebros/claves_api.py`.
7. **Versions** are 6.2.240 to 6.2.243 (assigned at the start of the work), not the next patch after 6.2.209; the branch is cut from `0f034288`.
8. **The gate no longer degrades** (orchestrator, 2026-12-26; replaces "existing state/project degradation" of R3 for the gate): a `prefs.toml`, `permisos.toml` or `hooks.toml` of any layer that cannot be read denies everything. A project's external sections are skipped by `leer_prefs` instead of refused, and `PUT /api/prefs`/`/api/modos` answer the values in force. Point 2 still holds for the readers that are not the gate. Not changed: a valid project layer still overrides the state per key (P-120), so a repository could lift the user's own denials (A023-08). Replaced by point 12.
9. **What the gate refuses in the state files** (A023-01, A023-07, A023-09): a file that is there and cannot be opened, an unknown section, key, hook or hook mode and an invalid value, also where a higher layer decides. The sections other modules model keep degrading in the state and project layers. The other readers drop an unknown key of the state, as before.
10. **`PUT /api/permisos` answers `409` while the system declares `reglas`** (A023-10): the interface sends back the list it was shown, which would replace the user's rules.
11. **`GET` and `PUT /api/modos` answer the modes of the gate** (A023-06), with `motivo` when it denies everything.
12. **A project only adds limits** (owner, 2026-12-27, ADR-0086; replaces the last sentence of point 8): its values, rules, hooks and agents are decided together with what governs without it, and the stricter applies. It may tighten what the system declares too. `terminal.shell` and `[server]` are no longer read from a project.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-26 · Owner decided B-5 (state-only approvals) and I-6 (no new substitution surface); spec approved under ADR-0078 and tasks opened.
- 2026-12-26 · T1, T2 and T3 developed and committed; full suite left to CI, and r2 not opened.
- 2026-12-26 · Audit of the revision: FAIL with 13 findings, A023-01 to A023-13, fixed on `fix/023-audit` in 6.2.400 to 6.2.410 (A023-08 in the documents only: the precedence is the owner's decision).
- 2026-12-27 · The owner decided P-120: the stricter rule wins (ADR-0086). Implemented on `fix/config-and-web-safety`.
