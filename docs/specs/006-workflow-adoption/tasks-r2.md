# Tasks r2 · Spec 006 · Workflow adoption, architecture

- **Status:** open
- **Spec:** `spec.md`, revision r2; design in `design.md`
- **Developer:** one (a fresh subagent per assignment): T1 writes the profile the review reads, so they run in order.
- **Branch:** `feat/006-workflow-adoption-r2`, base `059ac5df` (the head of `feat/006-workflow-adoption`), worktree `.claude/worktrees/006-workflow-adoption-r2`

## Steps

The project's pending-work queue is the `## Steps` index of `tasks-r1.md`; r2 covers its step 4 (architecture profile and plan-versus-code review, with the plan-versus-code drift of spec 001, the re-check of P-034's evidence before spec 013, and the checks the inventory sends here). One PR per revision (owner, 2026-10-25); this revision's PR is opened when r2 closes.

## Tasks

| ID | Task | Files it touches | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | Architecture profile: `.claude/architecture.json` declaring what `docs/architecture/layers.md` plans, validated | `.claude/architecture.json` | R9 | architecture (profile mode) | done | `761a4eb7` |
| T2 | Plan versus code: `/architecture review all` plus the reading of `docs/architecture/layers.md` produce `docs/architecture/plan-vs-code.md`, one row per rule-and-area pair that deviates, and the report under `docs/architecture/reports/` | `docs/architecture/plan-vs-code.md`, `docs/architecture/reports/*` | R10 | architecture (review mode) | done | `1f5a9ffa` |
| T3 | The owner's decisions: every row of `plan-vs-code.md` gets the owner's decision with its date, and each decision becomes an ADR; the documents the owner chose to update are updated | `docs/architecture/plan-vs-code.md`, `docs/adr/NNNN-*`, the documents the owner names | R11 | — | done | `9d6e1b85`, `d4371d6d`, `b9ed2f03`, `21ad9462` |
| T4 | The nine gates green on the revision's head (R8) | — | R8 | verification-before-completion | done | gates run in the worktree |
| T5 | Round audit. **The auditor does it** | — | all | — | pending | — |

Skills, with their exact path for the brief: architecture: `D:\another-project\skills\architecture\SKILL.md`; verification-before-completion: `C:\Users\user\.config\opencode\skills\verification-before-completion\SKILL.md`.

Order: T1 → T2 → T3 → T4 → T5. T1 first: the review reads the profile. T3 cannot start until the owner decides every row: the developer stops at the end of T2 and reports, and T3 is assigned when the decisions exist. Forecast: the profile ~90 lines, the review ~300, the ADRs ~200.

## Exploration

- `docs/architecture/layers.md` §1 and §5: the four layers, their depth order and rules R1–R6 (`layers.md:12-35`, and the rules' section), which `src/multiagentg/` is checked against by `mag capas --check`.
- `CLAUDE.md` §5: the nine gate commands, which `commands.verify` copies.
- `src/multiagentg/`: the zone; `vendor/` stays outside every zone (design, r2).
- The inventory's items for this step: spec 001's plan drift (`mag reset`, the band-drop warning, the multi-platform channels; plan lines 222, 250-254, 275-287, 311 at `4247b06d`), the re-check of P-034's evidence (`presentation/cli.py:1263` and `agent_server.py:575` create the gate), `command_basename` resolving `./cat` to `cat` (`docs/audits/HARDENING.md:51`), skills `!cmd` with full privileges (`docs/audits/HARDENING.md:42`; to spec 003 r2 if confirmed), the conversation export of spec 003, the purge of expired `reset_at` and no hop after executed tool calls (spec 001 §6.2, §6.5).

## How it is verified

```
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'   # passes on exit 1
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check --python-platform linux
uv run --locked mag capas --check
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider --basetemp C:\Users\user\AppData\Local\Temp\opencode\t-r2\pt -rfEs
cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run
uv run --locked python scripts/auditar_dependencias.py
uv run --locked python scripts/gate_origenes.py
python D:/another-project/skills/architecture/scripts/check.py --validate
```

Plus `check.py --all` for the review. The suite's expected baseline on this workstation: 6200 passed, 4 skipped and the 16 errors of P-104; a run that differs is reported with its difference. The revision's PR carries the CI.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R9 | `python D:/another-project/skills/architecture/scripts/check.py --validate` exits 0; `git ls-files .claude/architecture.json` lists it; `layers` is in the pattern catalog |
| R10 | the report exists; every row's evidence is confirmed by `git grep` or `ls`; the report of `/architecture review` is under `docs/architecture/reports/`; one `PROBLEMS.md` entry for the report |
| R11 | each row cites its ADR; the README index lists them; the "update the document" rows have a commit that changes the document |
| R8 | the gates above, and the PR's `gh pr checks` green |

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-10-26 · Revision opened on `feat/006-workflow-adoption-r2` from `059ac5df`, worktree `.claude/worktrees/006-workflow-adoption-r2`, while the r1 PR (#33) is open and unmerged: the owner's decision of one PR per revision needs a branch of its own per revision.
- 2026-10-26 · T1 done (dev1): `.claude/architecture.json` with one zone `src/multiagentg`, the four layers in depth order, the seven packages R4 bans as `forbidden` for domain and application, and `commands.verify` from `CLAUDE.md` §5; `check.py --validate` exit 0. T2 done: `check.py --all` over 147 files, 2 findings (`location` × `tooling`, medium), 18 rows in `plan-vs-code.md` (PC-01 to PC-18) each with its outcome and the owner's decision pending; the report and its JSON in `docs/architecture/reports/2026-10-26-all.*`; one `pending ID` entry in `PROBLEMS.md`. `check.py --branch` exits 1 with 1 finding (`tooling/layers.py`), no `high` anywhere.
- 2026-10-26 · T3 done (dev1): the owner decided every row of `plan-vs-code.md` with its recommended outcome (12 update the document, 6 fix the code), grouped into ADR-0065 to ADR-0072; `layers.md` §8 names tooling outside the layers and presentation's bridges; P-034's evidence corrected. ADR-0068 and ADR-0069 are `accepted` because their effect lands in r3 and in spec 003 r2.
- 2026-10-28 · T4 done (the orchestrator itself, no subagent, to keep one agent at a time): the nine gates on the merged head `df5f5163` (main merged in for the dependency fixes and the P-104/P-105 repairs). Suppressions 0, format 413 files, ruff, ty, `mag capas` and the origin gate green; suite **6202 passed, 4 skipped, 16 errors** (the 16 are the `test_vendor_superficies` half of P-104: no `sh` on this workstation, the documented baseline); canvas 862 tests; dependencies 0 pending (the two accepted advisories: litellm''s proxy-admin CVE and deepmerge, which has no fixed release).
