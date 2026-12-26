# Tasks r1 · Spec 022 · Local System One structured decisions

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; route mounting, schemas, transport and accounting are one provider contract
- **Branch:** `feat/022-systemone-structured-decisions`, explicit base `origin/main` at `dd0f0f75`, worktree `.claude/worktrees/systemone-structured-decisions`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement the authenticated compatible System One route, exact schemas/pass-through, bounded TypeSafe transport, safe status matrix, usage accounting and guide | `src/multiagentg/domain/systemone.py`; `src/multiagentg/infrastructure/systemone.py`; `src/multiagentg/infrastructure/agent_server/systemone_route.py`, `agent_server.py`; `tests/multiagentg/test_systemone.py`, `test_systemone_route.py`; `docs/guides/systemone.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1–R9 | test-driven-development, work-unit-commits | done | `b9cf8028`, `de49ec79`, `a69c1d4c`, `cd904dd3` |
| T2 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | in progress | — |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 is the only implementation unit. Forecast: about 1,400 written lines, above the indicative 400 because official per-type schemas, original-JSON pass-through, mounted auth ordering and the full transport/error/response matrix require extensive tests; no case is dropped to fit.

## Exploration

- Register before `_registrar_rutas_propias` takes its `propias` snapshot; handler-only auth is too late. Use `_require_bearer`/`_check_bearer_or_401`, not `autenticar_peticion`.
- Existing request cap is 32 MiB and ADR-0039 requires 413 → auth → 422 → execution.
- TypeSafe optional/null rules differ by question type; Score criteria entries never accept null.
- `UsoV1.contar` needs `Usage(prompt_tokens=..., completion_tokens=...)`; direct construction preserves actual 0/0 and leaves total/cache/reasoning unset.
- Review-r1's 4 blocks, 3 important and 1 minor are all applied. B-4 chose compatible upstream-status preservation under the owner's local-compatible-route decision.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_systemone.py tests/multiagentg/test_systemone_route.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_brain_v1_endpoints.py tests/multiagentg/test_b11_agent_server_401.py tests/multiagentg/test_p115_uso_y_dinero.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | Route/auth order, Bearer key, upstream errors | 413/401/403/422 ordering, scoped-key parity, no-upstream-on-refusal, secret/body sentinels and fixed safe error bodies |
| API contract | `/v1/systemone`, request/response JSON | Full per-type/null/boundary matrix, original decoded-value pass-through, answer correspondence and compatible status/Retry-After matrix |
| Dependencies | `pyproject.toml`, `uv.lock`, existing httpx/pydantic only | `uv lock --check`, dependency audit and proof that no SDK is added |
| CI workflows and scripts | release fixture only | release/version tests, suppressions and AST duplicate-name scan |
| Cross-cutting configuration | `TYPESAFE_API_KEY`, proxy/deadline/cap and product version | Missing/blank key, `trust_env=False`, wall-deadline slow drip, 2 MiB boundary and version/Cargo checks |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or real TypeSafe traffic. CI is the suite of record; provider transport is always fake.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Route snapshot membership, exact helper/credentials and 413/auth/422/no-upstream order |
| R2–R3 | Official request types, optional/null rules, numeric boundaries and unaltered model/value forwarding |
| R4–R5 | Fixed URL/auth/no-proxy/wall deadline/incremental cap/no redirects and original decoded-JSON identity |
| R6 | Exact answers/model/usage families and question-criteria-probability-legend correspondence |
| R7 | Complete local/upstream status map, fixed details, Retry-After and secret/body sentinels |
| R8 | One direct Usage conversion including 0/0 and zero entries on failures |
| R9 | No SDK/second route/real traffic, existing suites, guide and synchronized release surfaces |

## Open problems folded in

None related: P-124 remains the aggregate parity tracker and is not deleted by this single row; `PROBLEMS.md` was checked on 2026-12-06.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-06 · Owner selected local `/v1/systemone`; review-r1's 4 blocks, 3 important and 1 minor are applied and the spec is approved autonomously under ADR-0078.
