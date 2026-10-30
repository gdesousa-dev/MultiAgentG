# Tasks r3 · Spec 006 · Workflow adoption, the code fixes of the review

- **Status:** open
- **Spec:** `spec.md`, revision r3; design in `design.md`
- **Developer:** one (a fresh subagent per task; the tasks touch disjoint files and run in the design's order)
- **Branch:** `feat/006-workflow-adoption-r3`, base `origin/main` (`9720f52c`, which carries r1 and r2), worktree `.claude/worktrees/006-workflow-adoption-r3`

## Steps

Step 5 of the queue of spec 006: the code fixes the owner decided on 2026-10-26 (ADR-0068), one task per row.

## Tasks

| ID | Task | Files it touches | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | PC-07: `command_basename` resolves `./cat` to `cat`, so a path-written command is judged as the system binary: classify the literal path and fail closed, with a test | `src/multiagentg/domain/commands/{classify,views}.py`, `tests/multiagentg/test_gate_ejecucion.py` (done: the classification lives there, not in infrastructure/api) | ADR-0068 (PC-07) | test-driven-development | done | `3d161e1b` |
| T2 | PC-06, first half: `git clone` without `--` and `/admin/api/files` without confining: fix the arguments, confine the path, with tests | `src/multiagentg/infrastructure/git/cached_repo.py`, `src/multiagentg/infrastructure/api/server.py` (the `/api/files` route), their tests | ADR-0068 (PC-06) | test-driven-development | done | `d4d6c6f1` |
| T3 | PC-03: the band-drop warning is computed and discarded: `RouterResult` carries it and the CLI/server shows it, with a test | `src/multiagentg/application/ladder/failover.py`, `src/multiagentg/application/brain_routing/router.py`, `src/multiagentg/presentation/cli.py`, their tests | ADR-0068 (PC-03) | test-driven-development | done | `a47ca941` |
| T3b | PC-03, `/v1` half: publish the band drop in the `/v1` response (the router result now carries it) with its test | `src/multiagentg/infrastructure/agent_server/agent_server.py`, `tests/multiagentg/test_brain_v1_endpoints.py` | ADR-0068 (PC-03) | test-driven-development | done | `2d6a6600` |
| T4 | PC-02: `mag reset` does not exist although the plan promises it: either implement it or say in the docs that it does not exist (the owner decided "fix the code": implement it minimally, documented in `mag --help`), with a test | `src/multiagentg/presentation/cli.py`, its tests, `docs/guides/*` where the commands are listed | ADR-0068 (PC-02) | test-driven-development | done | `f4fd7128` |
| T5 | PC-09: the conversation export: the canvas offers `utils/transcript-export` and the product only has `/api/diagnostico`: expose the export with its test | `src/multiagentg/infrastructure/agent_server/mag_api.py` (`/api/diagnostico`), `vendor/agent-canvas/src/components/features/conversation/transcript-export-modal.tsx` plus its tests | ADR-0068 (PC-09) | test-driven-development | done | `c7ed4724`, `436f126e` |
| T6 | The nine gates, with the revision's single patch bump (runtime code changes) | the six version sources and `uv.lock` | R8 (`CLAUDE.md` §5) | verification-before-completion | done | `97661cc5`, `0a39bdff` |
| T7 | Round audit. **The auditor does it** | — | all | — | pending | — |

Skills, with their exact path for the brief: test-driven-development: `C:\Users\user\.config\opencode\skills\test-driven-development\SKILL.md`; verification-before-completion: `C:\Users\user\.config\opencode\skills\verification-before-completion\SKILL.md`.

Order: T1 → T2 → T3 → T4 → T5 → T6 → T7. Each one, test first (red, then green), and one commit.

## Exploration

- The review's rows with their evidence: `docs/architecture/plan-vs-code.md` PC-02, PC-03, PC-06, PC-07, PC-09. **Re-measure each `file:line` at HEAD before using it: the HARDENING rows the table took them from predate the migration, and PC-07's pointed at `infrastructure/api/` when the classification lives in `domain/commands/` (T1 lost a round on that).**
- The decisions: `docs/adr/0068-*.md` (the six fixes land in r3) and `0069-*.md` (PC-08 goes to spec 003 r2, not here).
- `PROBLEMS.md` entries that each fix touches: P-096 (git filters), P-090 (vendor git), none for `mag reset`; the plans that promised them: `docs/specs/001-orchestration/spec.md` §6.6 and §7.
- `CLAUDE.md` §5 (the gates) and §4 (tests red before and green after, no future annotations).

## How it is verified

```
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'   # passes on exit 1
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check --python-platform linux
uv run --locked mag capas --check
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider --basetemp C:\Users\user\AppData\Local\Temp\opencode\r3\pt -rfEs
cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run
uv run --locked python scripts/auditar_dependencias.py
uv run --locked python scripts/gate_origenes.py
```

The suite's baseline in this repo: 6202+ passed, 4 skipped and the 16 errors of P-104 on a workstation without `sh` (on the runner it is green). Run the full suite once, in T6, alone. (Superseded on 2026-10-30 on branch `fix/small-fixes`: `2db87cdc` makes the tests resolve `sh` themselves, so with no `sh` on `PATH` the suite is 6256 passed, 0 skipped and 0 errors.)

## Requirement → tests

| Requirement | Tests |
|---|---|
| PC-07 | a `./cat` style command is judged by its path, not by the name, and an unknown path fails closed |
| PC-06 | `git clone` receives `--` and a path traversal in `/admin/api/files` is answered without serving outside the store |
| PC-03 | the band drop appears where it is computed (CLI and API) and its test sees it |
| PC-02 | `mag reset` resets what the plan says and is documented in `--help` |
| PC-09 | the export returns the conversation transcript and its test uses a conversation fixture |

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-10-28 · Revision opened on `feat/006-workflow-adoption-r3` from `origin/main` (`9720f52c`, which carries r1 and r2): the code fixes the owner decided on 2026-10-26, one per row.
- 2026-10-28 · T1 done (`3d161e1b`): a verb written as a path is judged as written, not by its basename; 5 tests RED then GREEN and 29 pass in the gate's file. The table's paths are corrected at HEAD in this same commit.
- 2026-10-28 · T2 done (`d4d6c6f1`): git clone closes with -- (without it a URL shaped -upload-pack=orden executes the command) and /admin/api/files confines to the data dir, with the default and the relative folders also confined. 5 + 6 tests RED then GREEN, 18 in the two files. The route's tests are in the new 	ests/multiagentg/test_api_files.py: 	ests/multiagentg/test_api*.py does not exist and the route was uncovered.
- 2026-10-28 · T3 done (`a47ca941`): RouterResult carries and_drop and the two bands and mag comando run warns; 5 tests RED then GREEN and the 59 of the neighbouring files green. T3b added: the /v1 half was outside T3's surfaces.
- 2026-10-28 · T3b done (`2d6a6600`): the /v1 answer carries the band drop in the X-Band-Drop header (both answer and streaming); 2 tests RED then GREEN and 23 in the file.
- 2026-10-28 · T4 done (`f4fd7128`): mag reset purges the failure register and is documented in --help and the README's usage block; 6 tests RED then GREEN and 42 in the file. There is no command list in docs/guides/ to update.
- 2026-10-29 · T5 done (`c7ed4724` plus the manifest declaration `436f126e`): GET /api/conversaciones/{id}/transcripcion reads the events the vendored server writes and the canvas export modal asks for it; 4 tests RED then GREEN and 20 in the file, re-measured on `18d0a83a` (the parent of `c7ed4724`): 4 failed and 16 passed, the fifth one already green because a missing route answers 404 (`test_transcripcion_de_conversacion_desconocida_es_404`). The canvas half is not executed here (no node_modules in this worktree): T6 runs it.
- 2026-10-29 · T6 corrected (`08be70a5`): the bump of `i18next-http-backend` to 4.0.4, which closed its two low advisories, breaks the canvas gate (15 vitest files fail at import with `JSONError` on the `?react` SVG; with 4.0.2 the suite is 73 files and 866 tests). It is back at 4.0.2 and both advisories are accepted in `scripts/auditoria_excepciones.toml` with the measurement and an expiry of 2027-01-27, recorded in `PROBLEMS.md`. The audit ends at 4 accepted and 0 pending.
- 2026-10-29 · T6 done: the nine gates on the revision's head. Suppressions 0, 
uff format 417 files, 
uff check, 	y, mag capas and the origin gate green; the suite **6234 passed, 4 skipped, 16 errors** (the 16 are the 	est_vendor_superficies half of P-104, the documented baseline: no sh on this workstation); the canvas 73 files and 866 tests; the dependency audit 2 accepted with a reason and 0 pending (i18next-http-backend had two new low advisories, closed at 4.0.4 in `92fab6e4`). The version goes to 6.2.74 in the six sources and in uv.lock, which its test demands.
- 2026-10-29 · The revision's version, with the reason for the jump recorded because the audit asked for it (round 1 of r3, H-3): which number each revision took — 6.2.58 was r1 of spec 006 (`bc89b98a`, one patch bump for the whole revision per R13), 6.2.59 was r2 of spec 001 (`7f8a6a8f`), 6.2.60 was r2 of spec 006 (`2db1efbc`) and 6.2.61 was r2 of spec 004 (`2acdf52e`, one above the adoption branch so that merging it is an increment). r3 lands on 6.2.74 because the bump takes main's 6.2.60 (`9720f52c`) plus the revision's 14 commits before it: 60+14, one number per commit. The jump is deliberate: it leaves outside this revision's range the numbers `feat/004-first-install-r2` already holds (6.2.61) and the ones its next bump will take (one above the adoption branch), so no two revisions claim the same figure. The version is not re-issued.
