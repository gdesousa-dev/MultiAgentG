# Tasks r1 · Spec 006 · Workflow adoption

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one (a fresh subagent per task, in order): every task edits documents the next one reads, so they cannot run in parallel.
- **Branch:** `feat/006-workflow-adoption`, base `4247b06d` (head of `chore/informes-y-traspaso-ch0rwt`; step 0's later commits merged in when green; spec, "Changes during revision r1"), worktree `.claude/worktrees/006-workflow-adoption`

## Steps

Pending: the orchestrator writes it from the pending-work inventory before T9 (R14).

## Tasks

| ID | Task | Files it touches | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | Migration: `git mv` of the six sources (commit 1); header blocks, micro specs 003–005, task tables, the path in `test_plan_dice_lo_que_hay.py` (commit 2) | `docs/plans/**`, `docs/superpowers/**`, `docs/specs/00[1-5]-*/**`, `tests/multiagentg/test_plan_dice_lo_que_hay.py` | R1 | work-unit-commits | pending | — |
| T2 | Renames only: `PROBLEMAS.md` → `PROBLEMS.md` (commit), then the three R4 `git mv` (commit) | `PROBLEMAS.md`, `PROBLEMS.md`, `docs/ARCHITECTURE_LAYERS.md`, `docs/ENTORNO-Y-PRUEBAS.md`, `docs/RUNNER.md`, `docs/architecture/layers.md`, `docs/guides/*.md` | R4, R6 | work-unit-commits | pending | — |
| T3 | ADRs: `docs/adr/README.md` and one ADR per decision of `MEMORIA.md` and `AGENTS.md` §6; then the `Decisions` field of the migrated headers (separate commit) | `docs/adr/**`, `docs/specs/00[1-5]-*/*.md` (header lines only) | R5 | architecture-decision-records, work-unit-commits | pending | — |
| T4 | `CLAUDE.md` per the design outline, with the rule table in the report | `CLAUDE.md` | R3 | cognitive-doc-design | pending | — |
| T5 | Root and history: `HANDOFF.md` rewritten (state only), `docs/history/milestones-2026.md`, `docs/architecture/orchestration.md`, traps to the environment guide, `docs/auditoria` → `docs/audits`, `AGENTS.md` and `MEMORIA.md` removed | `HANDOFF.md`, `AGENTS.md`, `MEMORIA.md`, `docs/history/**`, `docs/architecture/orchestration.md`, `docs/guides/environment-and-tests.md`, `docs/auditoria/**`, `docs/audits/**` | R2 | work-unit-commits | pending | — |
| T6 | Live documents in English and every reference to moved or retired documents, each with the tests that read them; patch version bump for the commits touching `src/` or `pyproject.toml` | `README.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`, `docs/architecture/layers.md`, `docs/guides/*.md`, `docs/ladder.example.toml`, the files of the design's "Other references" list, the tests of the design's list, `.github/workflows/tests.yml` (line 1 only), `pyproject.toml`, `uv.lock` | R4 | test-driven-development, work-unit-commits | pending | — |
| T7 | Post-PR loop reads `PROBLEMS.md` too (test first), patch version bump | `src/multiagentg/infrastructure/postpr/tareas.py`, `tests/multiagentg/test_postpr_infra.py`, `pyproject.toml`, `uv.lock` | R13 | test-driven-development | pending | — |
| T8 | Problems and configuration: every entry checked against its Verification, `PROBLEMS.md` in English with the design header, `pending ID` entries from `HANDOFF.md` §9, audit status lines, `.gitignore`, `.claude/handoff.json` | `PROBLEMS.md`, `docs/audits/*.md` (first line), `.gitignore`, `.claude/handoff.json` | R6, R7, R2 | verification-before-completion | pending | — |
| T9 | Queue: the revision rows (`not opened`) and the micro specs of the `## Steps` index, each listing the IDs and items it carries | `docs/specs/*/spec.md` (Revisions and, for new micro specs, the whole file), new `docs/specs/0NN-*/spec.md` | R14 | — | pending | — |
| T10 | All gates green on the branch head (R8) | — | R8 | verification-before-completion | pending | — |
| T11 | Round audit. **The auditor does it** | — | all | — | pending | — |

Skills, with their exact path for the brief: work-unit-commits: `C:\Users\user\.agents\skills\work-unit-commits\SKILL.md`; architecture-decision-records: `C:\Users\user\.config\opencode\skills\architecture-decision-records\SKILL.md`; cognitive-doc-design: `C:\Users\user\.agents\skills\cognitive-doc-design\SKILL.md`; test-driven-development: `C:\Users\user\.config\opencode\skills\test-driven-development\SKILL.md`; verification-before-completion: `C:\Users\user\.config\opencode\skills\verification-before-completion\SKILL.md`.

Order: T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9 → T10 → T11, the design's order of operations (renames before rewrites; ADRs before `CLAUDE.md` points to them; `CLAUDE.md` before `AGENTS.md` is removed; problems after the code fix; the queue last, from the final `PROBLEMS.md`). Forecast: ~5,000 lines moved or written, most of them translation and ADRs (T3 ~1,200, T5 ~600, T6 ~1,500, T8 ~400); T1, T2 are moves; T7 ~40.

## Exploration

- `AGENTS.md:38-52`, `:99`: rules that contradict the workflow (spec, Why).
- `MEMORIA.md:47-253`: decisions; `:85-88`, `:251-253`: repo rules; `:264-370`: milestone log.
- `HANDOFF.md:40-157`: 21 environment traps; `:205` debt.
- Tests that read documents: `test_workflow_canvas.py:76-89`, `test_capas.py:3,121-133`, `test_runner_propio.py:192`, `test_telemetria_powershell.py:164`, `test_workflow_loop_post_pr.py:199`, `test_plan_dice_lo_que_hay.py:12`.
- `scripts/gate_origenes.py:16-37`: blocked words and brand names in every tracked file (the list is in the script).
- `.gitignore:2` ignores `.claude`; `infrastructure/postpr/tareas.py:8` reads `PROBLEMAS.md`.
- Line numbers are at `1211dfeb`; T1's brief re-states them at the base commit.

## How it is verified

```
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'   # passes on exit 1
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check --python-platform linux
uv run --locked mag capas --check
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run
uv run --locked python scripts/auditar_dependencias.py
```

Plus the per-requirement checks of `spec.md`. The CI of the PR runs on the self-hosted runner; the orchestrator reads `gh pr checks`.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | sha proofs from git objects, `ls docs/specs`, `git log --follow`, placeholder grep, row counts |
| R2 | `git ls-files ':(glob)*.md'`, `test -e` of retired paths, milestone sha, `wc -l HANDOFF.md`, audit status lines |
| R3 | `wc -l CLAUDE.md`, rule table, forbidden-words grep, Language rule grep, origin gate |
| R4 | Spanish-word grep, `git log --follow`, references `git grep`, changed-assertions list |
| R5 | decision-line map, README index, `Sources` grep |
| R6 | `PROBLEMS.md` checks, `git grep PROBLEMAS.md`, `check-ignore --no-index`, `problems_open.py` |
| R7 | per-entry table, commit messages, heading/Verification counts |
| R8 | the gates above, `gh pr checks` |
| R13 | new test in `test_postpr_infra.py`, red then green; version and lock in the commit |
| R14 | item table, P-ID loop over `docs/specs/*/spec.md`, `Tasks` cells resolve |

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-10-25 · Revision opened on `feat/006-workflow-adoption` from `4247b06d`, worktree `.claude/worktrees/006-workflow-adoption`; owner's goal of the same day.
