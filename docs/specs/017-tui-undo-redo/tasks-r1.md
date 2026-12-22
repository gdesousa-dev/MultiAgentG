# Tasks r1 · Spec 017 · TUI undo and redo commands

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; command precedence, captured identity, client validation and worker behavior are one TUI exposure unit
- **Branch:** `feat/017-tui-undo-redo`, explicit base `origin/main` at `dd0f0f75`, worktree `.claude/worktrees/tui-undo-redo`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Expose `/undo` and `/redo` with MCP-safe dispatch, captured conversation identity, exact client validation and deferred-worker tests | `src/multiagentg/presentation/tui.py`; `src/multiagentg/infrastructure/agent_server/tui_client.py`; `tests/multiagentg/test_tui_history.py`, `test_tui_cliente.py`, `test_tui_mcps.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1–R5 | test-driven-development, work-unit-commits | pending | — |
| T2 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 is the only implementation unit. Forecast: about 650 written lines, above the indicative 400 because malformed-success fields, MCP precedence and deferred-target behavior each need independent tests; no matrix case is dropped to fit.

## Exploration

- `tui.py` handles `_linea_pedida` first; history commands must not intercept MCP input. Ordinary sends already use `partial(self._enviar, texto)` with exclusive `enviar`.
- Capture `self.abierta` at submission so a later selection cannot retarget file restoration. No-open recognized commands clear the composer and use the existing guidance.
- `Resultado.respuesta()` carries `sentido`, complete `paso`, `resguardo`, `aviso`, `punto`, `limite`; only `paso.id` is rendered, never the whole step.
- `_post` handles HTTP/transport failures but successful invalid JSON belongs to wrapper validation, with fixed `invalid history response` detail.
- Review-r1's 3 blocks and 2 important are all applied.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_tui_history.py tests/multiagentg/test_tui_cliente.py tests/multiagentg/test_tui_mcps.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_historial_agente.py tests/multiagentg/test_vendor_historial_agente.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | Authenticated history routes, target identity and response detail | Both-header checks, no-open/no-route, submission-time target after selection change and rejected response/body/credential sentinels |
| API contract | Client wrappers and history response validation | Exact routes/body, all missing/wrong fields, extra-field ignore, wrong sentido, bool punto/limite and fixed `ErrorTui(0, "invalid history response")` |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and dependency audit without new dependencies |
| CI workflows and scripts | release fixture only | release/version tests, suppressions and AST duplicate-name scan |
| Cross-cutting configuration | TUI worker/product version | MCP-first precedence, ordinary-message preservation, deferred coroutine and synchronized version/Cargo metadata |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or alter backend history semantics. CI is the suite of record.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Ordinary exact commands/whitespace, MCP non-interception and existing empty/other-input behavior |
| R2 | Exact routes/body/headers/proxy/timeout and complete malformed-success matrix |
| R3 | Immediate clear, captured id after deferred selection change, exclusive `enviar`, deferred coroutine, safe fields and refresh |
| R4 | No-open cleared composer/guidance, HTTP/transport failures and every invalid 2xx class with redaction/no refresh |
| R5 | Existing backend/history suites, no second engine and synchronized release surfaces |

## Open problems folded in

None related: P-124 remains the aggregate parity tracker and is not deleted by this row; `PROBLEMS.md` was checked on 2026-12-06.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-06 · Review-r1's 3 blocks and 2 important are applied; spec approved autonomously under ADR-0078.
