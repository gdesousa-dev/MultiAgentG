# Tasks r1 · Spec 015 · Websearch as an agent tool

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; registration, gate, body, mount and tests are one coupled behavior
- **Branch:** `feat/015-websearch-agent-tool`, explicit base `origin/main` at `213e484235abb538c33835e6c0a2931a3972b9ea`, worktree `.claude/worktrees/websearch-agent-tool`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Register and wire the websearch agent tool with policy, one gate, shared rate/accounting, secret-safe observations, tests and guide | `src/multiagentg/infrastructure/agent_server/websearch_body.py`, `websearch_tool.py`, `agent_server.py`, `gate_ejecucion.py`; `tests/multiagentg/test_websearch_tool.py`; `docs/guides/web-search.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract | R1–R8 | test-driven-development, work-unit-commits | pending | — |
| T2 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 is the only implementation unit and includes its tests and documentation. Forecast: about 650 written lines, above the indicative 400 because the vendor-registry probes and gate/accounting matrix are substantial; correctness takes precedence.

## Exploration

- `imagegen_body.py` and `imagegen_tool.py` are the body/registration template; `webfetch_tool.py` supplies the external-read annotation analogue.
- `agent_server.py:1777-1823` installs tools before tolerance; `:1867-1885` injects shared services after routes exist.
- `gate_ejecucion.py:1324-1427` maps tool actions to permission resources and owns the single confirmation.
- `web/search.py`, `web/providers.py`, `domain/websearch.py` and `websearch_route.py` already provide policy, provider, destination and cost behavior.
- `mag_api.py:1697-1719` is the legacy route and remains unchanged; its limiter is intentionally shared.
- Review r1 resolved observation JSON/429 text, empty-query order, disabled warnings, provider-error redaction, release surfaces and route-preservation checks.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_websearch_tool.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_gate_webfetch.py tests/multiagentg/test_web_search.py tests/multiagentg/test_websearch_prefs_layers.py tests/multiagentg/test_web_investigar.py tests/multiagentg/test_limite_frecuencia.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `websearch_body.py`, `websearch_tool.py`, `gate_ejecucion.py`, provider-policy tests | Run touched tests plus `test_gate_webfetch.py`, `test_web_search.py`, `test_websearch_prefs_layers.py`; prove deny/off/over-rate sends no request and sentinel keys never escape |
| API contract | `agent_server.py`, `gate_ejecucion.py`, tool schema and observations | Vendor subprocess schema/resolution probes; unchanged `/api/investigar` tests; `git diff --exit-code origin/main...HEAD -- src/multiagentg/infrastructure/agent_server/mag_api.py` |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep and AST duplicate-name scan |
| Cross-cutting configuration | product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or real provider traffic. CI is the suite of record; provider clients are faked at the existing registry boundary.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Vendor schema probe; empty/whitespace body tests prove no gate, rate, provider or accounting side effect |
| R2 | Two-layer policy, disabled, unknown-provider, destination and cost tests |
| R3 | Deny/ask/allow gate tests with exactly one vendored confirmation |
| R4 | Mounted-limiter identity and 429 observation with exact detail/Retry-After; no request/accounting |
| R5 | Mounted `uso_v1` identity; JSON `contado` true/false and one count per answered call |
| R6 | Fresh-process enabled/disabled installation probes, idempotence, tolerance warning and per-call disable |
| R7 | Successful/failing fake-provider sentinel scans of arguments, observations, logs and preferences |
| R8 | Unchanged `mag_api.py` diff and legacy route tests; eight-source version checks and `uv lock --check` |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-04. P-124 is the aggregate parity tracker and remains open until every deep-audit row closes; this task does not delete it.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-05 · Owner approved spec 015 and all review-r1 proposals; tasks drafted pending the integrated base.
