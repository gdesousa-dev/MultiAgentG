# Tasks r1 · Spec 020 · Direct websearch provider clients

- **Status:** tasks done and audits 1 and 2 applied; PR not yet merged
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; T2 registers and accounts the clients delivered by T1, so the tasks are sequential
- **Branch:** `feat/020-websearch-direct-providers`, explicit base `origin/main` after spec 015 merges, worktree `.claude/worktrees/websearch-direct-providers`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement four standard-library provider adapters with exact requests, bounded transport, provider-specific normalization and sanitized errors, with fake-transport tests | `src/multiagentg/infrastructure/web/providers_http.py`; `tests/multiagentg/test_websearch_providers.py`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1–R4 | test-driven-development, work-unit-commits | done | `035791af` |
| T2 | Register the four providers, extend the existing registry/accounting tests, document configuration and synchronize release sources | `src/multiagentg/infrastructure/web/providers.py`; `tests/multiagentg/test_web_search.py`; `docs/guides/web-search.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | API contract, Dependencies, CI workflows and the scripts they call, Cross-cutting configuration | R1, R5, R6 | test-driven-development, work-unit-commits | done | `ae9c6e85` |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | done | fixes `2c260adb`, `9ccc9f26` |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 before T2; the registry cannot dispatch unimplemented clients. Each task, test first. T1 and T2 each increment the patch and synchronize all eight release sources plus `uv.lock` in their own runtime commit. Forecast: about 1100 written lines (T1 850, T2 250), above the indicative 400 because the four-provider malformed/status/secret matrix is substantial; correctness takes precedence.

## Exploration

- `infrastructure/web/providers.py:25-35,53-65` is the closed registry/dispatch point and currently contains Tavily only.
- `domain/websearch.py:37-38,45-60` fixes immutable provider metadata and the existing result cap of five.
- `infrastructure/web/search.py:129-176` owns policy, gate, limiter and one-count-after-success accounting; provider adapters stay below it.
- `tests/multiagentg/test_web_search.py:136-140` asserts the exact current registry and must become the five-provider pipeline matrix.
- `agent_server/mag_api.py:1700-1722` is the legacy Tavily route and remains unchanged; `test_web_investigar.py` proves compatibility.
- Review r1 resolved per-field normalization, valid-item cap order, safe error forms, JSON/status semantics, whitespace credentials and existing-test ownership.
- Spec 015 supplies `test_websearch_tool.py` on the integrated base; no hosted connector or second route belongs here.
- No branch/worktree is opened until the correction and spec 015 are merged, matching the active HANDOFF dependency order.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_websearch_providers.py tests/multiagentg/test_web_search.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_websearch_tool.py tests/multiagentg/test_web_investigar.py tests/multiagentg/test_limite_frecuencia.py tests/multiagentg/test_websearch_prefs_layers.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py tests/scripts/test_topes_de_dependencias.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `providers_http.py`, provider secret/error tests | Run touched tests; prove missing-key/query-limit failures open no socket and secret/body/exception sentinels never escape |
| API contract | `providers.py`, `providers_http.py`, normalized results | Exact decoded request/status/normalization matrix plus unchanged `test_web_investigar.py`; `git diff --exit-code origin/main...HEAD -- src/multiagentg/infrastructure/agent_server/mag_api.py` |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check`, `uv run --locked python scripts/auditar_dependencias.py`, and `uv run --locked pytest --collect-only -q` |
| CI workflows and the scripts they call | version/release fixture | `tests/scripts/test_release_manifest.py`, `tests/multiagentg/test_version_unica.py`, suppressions grep and AST duplicate-name scan |
| Cross-cutting configuration | eight product version sources | Version-consistency tests and `cargo metadata --locked --no-deps --format-version 1` |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or real provider traffic. CI is the suite of record; all provider transports are fake and prove socket refusal where required.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Five-name registry, endpoints/secrets, unknown refusal, empty/whitespace/sentinel keys and socket/no-socket matrix |
| R2 | Exact methods/URLs/auth/content-type, decoded JSON/parsed queries, Unicode and query-length boundaries |
| R3 | Provider field matrix, first-valid-item cap, whitespace URLs, wrong types/list members, empty arrays and 500-character summaries |
| R4 | No proxies/redirects, wall deadline, 2 MiB+1, strict JSON, 200/201/204, fixed errors, Retry-After and secret sentinels |
| R5 | Existing-pipeline provider selection, one count per success including empty, no count on errors and no inferred price |
| R6 | No SDK/real traffic/second route, spec-015 and legacy compatibility, eight version sources and lock/dependency checks |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-12. P-124 is the aggregate parity tracker and remains open until every deep-audit row closes; these tasks do not delete it.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-12 · Independent review-r1 returned 1 block, 5 important and 2 minor findings; all proposals were applied and the orchestrator approved spec 020 under ADR-0078. Tasks drafted pending the integrated base.
- 2026-12-13 · Pre-opening correction: T1 and T2 each own same-commit release surfaces/versioning and the census uses the tracked version test. The branch still waits for spec 015 to merge.
- 2026-12-22 · T1 `035791af`, T2 `ae9c6e85`, mutation tests `1c872f3f`. Audit 1 on `1c872f3f`: WARNING, one important finding and five minors, fixed in `2c260adb`.
- 2026-12-25 · Audit 2: two minor deviations from R4, fixed in `9ccc9f26`.
- 2026-12-26 · Pipeline test fake `25fd7d94`; the deadline cut releases a blocked reader on both systems, `11ce3498`.
- 2026-12-26 · `origin/main` merged in `86aa03c5` (6.2.231): the cut lives in the brain probe alone and the guarded web reads use it. `d647535d` adds, outside R1–R6, that the brain probe connects only to the address it judged.
