# Tasks r2 · Spec 001 · Orchestration, the router's answer to an invalid request

- **Status:** closed
- **Spec:** `spec.md`, revision r2 (P-080's remaining part: `/v1` must answer 400, without the provider's text, when the provider rejects the request as invalid); the product contract is the spec's body.
- **Developer:** one (a fresh subagent).
- **Branch:** `feat/001-orchestration-r2`, base `059ac5df` (the head of `feat/006-workflow-adoption`, whose PR #33 is open), worktree `.claude/worktrees/001-orchestration-r2`

## Steps

Step 6 of the queue of spec 006; no index of its own (one spec, one repo).

## Tasks

| ID | Task | Files it touches | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | P-080: `/v1` answers 400 and carries no provider text when the request arrives with `INVALID_REQUEST`, with a test that fails before and passes after | the module that answers `/v1` (`src/multiagentg/infrastructure/agent_server.py:610-619`), its test (`tests/multiagentg/test_agent_server*.py` or the closest one, named in the report) | P-080 (r2) | test-driven-development | done | `2f2a8322` |
| T2 | The nine gates | — | R8 of the branch's derivation (`CLAUDE.md` §5) | verification-before-completion | done | `7f8a6a8f` |
| T3 | Round audit. **The auditor does it** | — | all | — | done | round audit |

Skills, with their exact path for the brief: test-driven-development: `C:\Users\user\.config\opencode\skills\test-driven-development\SKILL.md`; verification-before-completion: `C:\Users\user\.config\opencode\skills\verification-before-completion\SKILL.md`.

Order: T1 → T2 → T3. T1 first, test first. Forecast: ~60 lines of code and tests.

## Exploration

- `PROBLEMS.md` P-080 (its Evidence and Plan): every `TransportFailure` returns 502 at `src/multiagentg/infrastructure/agent_server.py:610-619`, including the one that says `INVALID_REQUEST`.
- The router already has part of the fix: `efe90ee4` (2026-10-05) "El router no salta de cerebro ante una petición inválida" left P-080 with the answer's shape pending.
- `docs/specs/001-orchestration/spec.md`: the product contract of `/v1` (errors and statuses) is in the body; the fix must not contradict it.
- `CLAUDE.md` §5: the nine gates, and §4: tests red before and green after.

## How it is verified

```
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check --python-platform linux
uv run --locked mag capas --check
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider --basetemp C:\Users\user\AppData\Local\Temp\opencode\t001r2\pt -rfEs
uv run --locked python scripts/gate_origenes.py
```

The suite's baseline on this workstation: 6200 passed, 4 skipped, 16 errors of P-104 and 0 failed; the canvas and dependencies gates are run by T2 as well. This revision's PR carries the CI; the vendored automation probe fails in the runner's CI for another reason (P-105), not because of this change.

## Requirement → tests

| Requirement | Tests |
|---|---|
| P-080 | a new test in the file of scope: an invalid request answered through `/v1` returns 400 with no provider text; RED before the fix, GREEN after |

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-10-26 · Revision opened on `feat/001-orchestration-r2` from `059ac5df`, worktree `.claude/worktrees/001-orchestration-r2`: step 6 of spec 006's queue, the part of P-080 that is left (the router's part landed in `efe90ee4`).
- 2026-10-26 · T1 done (dev1): `/v1` answers 400 without the provider's text when the failure is `INVALID_REQUEST`; new test in `test_brain_v1_endpoints.py:243` (RED `assert 502 == 400`, GREEN), the file 21 passed, neighbours 58 and 50 passed; ruff, ty, `mag capas` and the origin gate green. The real file is `agent_server/agent_server.py` (`agent_server` is a package). T2 bumps the patch version, since T1 changes runtime code (one bump per revision).
- 2026-10-26 · T2 done (dev1): the nine gates on `7f8a6a8f` (suite 6201 passed, 4 skipped, 16 errors of P-104, 0 failed, 14m52s; canvas 862 tests; dependencies 0 advisories; ruff, ty, `mag capas` and the origin gate green), and the patch bump to 6.2.59 carried to the six version sources.
- 2026-10-27 · T3 done: audit round 1 (`general` subagent, clean context, 14 probes) **closes** with 0 findings of the spec. P-080 verified: `/v1` answers 400 with no provider text (RED 502 with the pre-fix module, GREEN 400), 403 → PERMISSION stays 502, a `sk-falso` payload never appears in any body, and the six version sources read 6.2.59 together. The suite's delta against the baseline is 11 setup errors of `test_automat_servicio.py`: the P-105 load family, pre-existing/environmental, which the infrastructure of the branch does not touch. GGA not run: no `.gga`.
- 2026-10-27 · Revision closed (`spec-close` items 1 to 7). The final validation lives here, not in `spec.md`, because the spec's body is a migrated historical body proved by sha (spec 006 R1). Its PR is stacked on PR #33 (base `feat/006-workflow-adoption`): when r1 merges, it is retargeted to `main`.
- 2026-10-27 · Revision closed (`spec-close` items 1 to 7). The final validation lives here, not in `spec.md`, because the spec's body is a migrated historical body proved by sha (spec 006 R1). Its PR is stacked on PR #33 (base `feat/006-workflow-adoption`): when r1 merges, it is retargeted to `main`.
