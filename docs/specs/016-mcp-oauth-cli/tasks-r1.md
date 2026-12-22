# Tasks r1 · Spec 016 · MCP OAuth auth/logout CLI

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; CLI grammar, route wrappers, encrypted-state writes and secret-free failure behavior are coupled
- **Branch:** `feat/016-mcp-oauth-cli`, explicit base `origin/main` at `dd0f0f75`, worktree `.claude/worktrees/mcp-oauth-cli`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Add bounded secret-free MCP OAuth auth/logout, persisted-state labels, explicit-state isolation, tests and guide | `src/multiagentg/presentation/cli.py`, `src/multiagentg/infrastructure/agent_server/tui_client.py`, `src/multiagentg/infrastructure/mcp/configuracion.py`; `tests/multiagentg/test_mcp_estado_explicito.py`, `test_vendor_mcp_superficies.py`, `test_mcp_configuracion.py`, `test_tui_mcps.py`, `test_api_cli.py`; `docs/guides/mcp-depth.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Cross-cutting configuration | R1–R8 | test-driven-development, work-unit-commits | pending | — |
| T2 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 is the only implementation unit and includes its tests and documentation. Forecast: about 900 written lines, above the indicative 400 because the OAuth status matrix, fake-server flow, encrypted-store failure cases and secret-sentinel coverage are extensive; correctness takes precedence.

## Exploration

- `presentation/cli.py:730-795,2794-2867` has only list/add/remove; existing loopback clients default to `127.0.0.1:8082`.
- `tui_client.py:177-196,447-466` supplies both token headers and `trust_env=False`; callback wrapper is the missing client half.
- `mcp_router.py:293-312,671-782` defines start/status/callback, `callback_ready`, four job statuses and secret-bearing `oauth_state`.
- `sdk/mcp/config.py:353-477` separates dynamic `auth.state` from static `auth.authentication`.
- `configuracion.py:322-349` needs explicitness, not path comparison, for an explicitly named default state dir.
- Review r1 fixed the command grammar, bounded polling, non-echoing paste, whole-state logout, persisted-only list, atomic failure semantics and safe errors.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_mcp_estado_explicito.py tests/multiagentg/test_vendor_mcp_superficies.py tests/multiagentg/test_mcp_configuracion.py tests/multiagentg/test_tui_mcps.py tests/multiagentg/test_api_cli.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_b11_mcp_profundidad.py tests/multiagentg/test_b11_mcp_servidor_falso.py tests/multiagentg/test_cli.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `cli.py`, `tui_client.py`, `configuracion.py`, OAuth/callback/state tests | Run touched tests plus `test_b35_claves_en_vivo.py`, `test_vendor_auth.py`, `test_export_import.py`; assert every callback/token/client-secret sentinel is absent from output, argv and plaintext settings |
| API contract | OAuth start/status/callback wrappers and `MCPTestRequest` | Fake-server exact route/body/header tests plus existing `test_tui_mcps.py` and vendor MCP surface tests; no vendor diff |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check` and `uv run --locked python scripts/auditar_dependencias.py` |
| CI workflows and the scripts they call | version/release fixture only | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep and AST duplicate-name scan |
| Cross-cutting configuration | explicit state directory, `OH_PERSISTENCE_DIR`, `OH_SECRET_KEY`, product version | Polluted-environment subprocess matrix including explicit default; `MULTIAGENTG_HOME` isolation; version and Cargo metadata checks |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite, real third-party OAuth or a second server. CI is the suite of record; fake servers exercise the existing route contract.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Parser/usage matrix, NAME arity, default/explicit loopback URL and non-loopback refusal |
| R2 | Exact start/status/callback routes, canonical bodies, token headers, stored OAuth2 validation and unreachable server |
| R3 | Encrypted persisted state and complete sentinel-absence matrix on every success/failure path |
| R4 | Whole `auth.state` removal, static/sibling preservation, unknown/non-OAuth refusal, idempotence and store failure |
| R5 | Three no-probe list projections and four current-job statuses without `oauth_state` output |
| R6 | Blank/EOF/invalid callback, failed/malformed jobs, both timeouts and HTTP failures with unchanged state |
| R7 | Two non-default dirs plus explicit-default versus polluted inherited store, same-store/key integration and ambient isolation |
| R8 | Existing TUI/API MCP tests, no vendor edits, eight-source version consistency and lock checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-04. P-124 is the aggregate parity tracker and remains open until every deep-audit row closes; this task does not delete it.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-05 · Owner approved spec 016, all review proposals, whole-state logout and persisted-only OAuth list labels; tasks drafted pending the integrated base.
