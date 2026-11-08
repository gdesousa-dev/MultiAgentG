# Tasks r1 · Spec 006 · Workflow adoption

- **Status:** closed
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** two subagents, a fresh one per assignment: dev1 in the spec's worktree does T1, T2, T5–T10 in order (each edits documents the next reads); dev2 in `.claude/worktrees/006-workflow-adoption-dev2` (branch `feat/006-workflow-adoption-dev2`) does T3 and T4, which touch only `docs/adr/**` and `CLAUDE.md`, merged into the spec's branch by the orchestrator.
- **Branch:** `feat/006-workflow-adoption`, base `4247b06d` (head of `chore/informes-y-traspaso-ch0rwt`; step 0's later commits merged in when green; spec, "Changes during revision r1"), worktree `.claude/worktrees/006-workflow-adoption`

## Steps

The project's pending-work queue (R14), in execution order. The item table (46 items, source → step) is in the T9 report; the revision rows of each spec list the IDs they carry.

| Step | Repo / spec | Tasks | Unblocks | State | PR |
|---|---|---|---|---|---|
| 1 | step 0, branch `chore/informes-y-traspaso-ch0rwt` (P-102, P-063, P-062, P-104, dependencies) | verification: the seven gates green on its head | 2 | closed | PR #32 (merged into main by the orchestrator under the owner delegation) |
| 2 | 006 r1, the workflow adoption | `docs/specs/006-workflow-adoption/tasks-r1.md` | 3, 4 | closed | PR #33 (merged into main by the orchestrator under the owner delegation) |
| 3 | owner action: decide the `proposed` ADRs, the decisions steps 10-14 need, and the account actions (token rotation, repo settings) | `docs/adr/README.md` (rows marked `proposed`) | 9-14 | closed on 2026-11-07 | the verdicts are in `OWNER-DECISIONS-2026-11-07.md`: 20 accepted, 5 accepted with update, 3 rejected and replaced (0074, 0075, 0076, 0077), 0033 pending the hermes/dsh/grok report |
| 4 | 006 r2, the architecture profile and the plan-versus-code review | `docs/specs/006-workflow-adoption/spec.md` r2 | 5, 13 | closed | PR #36 (merged into main by the orchestrator under the owner delegation) |
| 5 | 006 r3, the code fixes of the review (PC-02, PC-03, PC-06, PC-07, PC-09; PC-08 goes to spec 003 r2) | `docs/specs/006-workflow-adoption/tasks-r3.md` | - | closed | PR #37 (merged into main as `95848411` by the orchestrator under the owner delegation) |
| 6 | 001 r2, P-080 (`/v1` answers 400 to an invalid request) | `docs/specs/001-orchestration/spec.md` r2 | — | closed | PR #35 (merged into main with PR #33) |
| 7 | 004 r2, the installer leftovers (P-030, P-029 a, P-084) | `docs/specs/004-first-install/tasks-r2.md` | 8 | closed | PR #38 (merged into `main` as `6135dcae` by the orchestrator under the owner delegation) |
| 8 | owner action: the clean-Windows run (P-025, P-036, P-103 end to end) | `docs/specs/004-first-install/tasks-r1.md` and `docs/specs/005-automations/tasks-r1.md` | — | pending | — |
| 9 | 007 r1, ci-hardening: P-102, P-104, P-035, P-098, P-010 | `docs/specs/007-ci-hardening/spec.md` r1 | — | approved by the owner on 2026-11-07 | P-035 and the P-102 half of the test deadlines are closed on main; the runner slot and P-104's PowerShell probe are left |
| 10 | 001 r3: P-032, P-066, P-065, P-053, P-079 | `docs/specs/001-orchestration/spec.md` r3 | — | approved by the owner on 2026-11-07 | P-032, P-066, P-079 and P-053 are closed on main; P-065 (`model_rankings`) is left |
| 11 | 008 r1, gate-surfaces: P-044, P-040, P-042, P-043, P-059, P-060; and 005 r2 (hooks and mode of the automations) | `docs/specs/008-gate-surfaces/spec.md` r1 | — | approved by the owner on 2026-11-07 | P-040 and P-043 are closed on main; P-042, P-044, P-059 and P-060 are left |
| 12 | 009 auth-token-hardening (P-075, P-092), 010 git-hardening (P-096, P-090), 011 canvas-hygiene (P-050, P-085, P-087), 012 supply-chain (P-029 b, c, P-063) | the `spec.md` r1 of each | — | approved by the owner on 2026-11-07 | P-092, P-096, P-090 and P-063 are closed on main; P-075, P-050, P-085, P-087 and the P-029 distribution half are left |
| 13 | 013 r1, dead code: P-034 | `docs/specs/013-dead-code/spec.md` r1 | 15 | approved by the owner on 2026-11-07 | its spec refreshed at `95848411` (`7126a4c3`) and re-verified at `26446a9e` |
| 14 | 002 r2 (post-PR loop) and 003 r2 (parity), as far as the owner approves | `docs/specs/002-post-pr-loop/spec.md` r2 and `docs/specs/003-product-parity/spec.md` r2 | 15 | pending | — |
| 15 | 014 r1, the code identifiers in English | `docs/specs/014-english-identifiers/spec.md` r1 | — | pending | — |

## Tasks

| ID | Task | Files it touches | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | Migration: `git mv` of the six sources (commit 1); header blocks, micro specs 003–005, task tables, the path in `test_plan_dice_lo_que_hay.py` (commit 2) | `docs/plans/**`, `docs/superpowers/**`, `docs/specs/00[1-5]-*/**`, `tests/multiagentg/test_plan_dice_lo_que_hay.py` | R1 | work-unit-commits | done | `5fa0266a`, `9eddbb15` |
| T2 | Renames only: `PROBLEMAS.md` → `PROBLEMS.md` (commit), then the three R4 `git mv` (commit) | `PROBLEMAS.md`, `PROBLEMS.md`, `docs/ARCHITECTURE_LAYERS.md`, `docs/ENTORNO-Y-PRUEBAS.md`, `docs/RUNNER.md`, `docs/architecture/layers.md`, `docs/guides/*.md` | R4, R6 | work-unit-commits | done | `33505b62`, `b2c8a7f9` |
| T3 | ADRs: `docs/adr/README.md` and one ADR per decision of `MEMORIA.md` and `AGENTS.md` §6; then the `Decisions` field of the migrated headers (separate commit) | `docs/adr/**`, `docs/specs/00[1-5]-*/*.md` (header lines only) | R5 | architecture-decision-records, work-unit-commits | done | `80a9a825` (merge `869e4419`) |
| T4 | `CLAUDE.md` per the design outline, with the rule table in the report | `CLAUDE.md` | R3 | cognitive-doc-design | done | `75ede599`, `c6388dbf` (merge `869e4419`) |
| T5 | Root and history: `HANDOFF.md` rewritten (state only), `docs/history/milestones-2026.md`, `docs/architecture/orchestration.md`, traps to the environment guide, `docs/auditoria` → `docs/audits`, `AGENTS.md` and `MEMORIA.md` removed | `HANDOFF.md`, `AGENTS.md`, `MEMORIA.md`, `docs/history/**`, `docs/architecture/orchestration.md`, `docs/guides/environment-and-tests.md`, `docs/auditoria/**`, `docs/audits/**` | R2 | work-unit-commits | done | `44d4a6b4`, `ee3b4526`, `f2662dbf`, `416cdec6`, `129b5256`, `6231050a` |
| T6 | Live documents in English, the `Decisions` field of the migrated headers, and every reference to moved or retired documents outside `src/` and `pyproject.toml`, each with the tests that read them | `README.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`, `docs/architecture/*.md`, `docs/guides/*.md`, `docs/ladder.example.toml`, `docs/specs/00[1-5]-*/*.md` (header `Decisions` lines only), the tests of the design's lists, `scripts/instalar-runner.ps1`, `scripts/final_validation.ps1`, `.github/workflows/tests.yml` (line 1 only) | R4, R5 | cognitive-doc-design, work-unit-commits | done | `fa09aac8`, `250d841f`, `18a5661f`, `70c30a1b`, `0ee59481`, `c89d48fa`, `3c2e5471`, `95d4f9f7`, `0add52c2` |
| T7 | After step 0 is merged in: post-PR loop reads `PROBLEMS.md` too (test first), the document references in `src/` and `pyproject.toml` comments, one patch version bump with `uv lock` | `src/multiagentg/infrastructure/postpr/tareas.py`, `tests/multiagentg/test_postpr_infra.py`, the `src/` files of the design's "Other references", `pyproject.toml`, `uv.lock` | R13, R4 | test-driven-development | done | `bc89b98a`, `d862c283` (merge `d48cfea7`) |
| T8 | Problems and configuration: every entry checked against its Verification, `PROBLEMS.md` in English with the design header, `pending ID` entries from `HANDOFF.md` §9, audit status lines, `.gitignore`, `.claude/handoff.json` | `PROBLEMS.md`, `docs/audits/*.md` (first line), `.gitignore`, `.claude/handoff.json` | R6, R7, R2 | verification-before-completion | done | `81949f8a`, `dc04de7d`, `d28cd449`, `7898d245`, `e4091819` |
| T9 | Queue: the revision rows (`not opened`) and the micro specs of the `## Steps` index, each listing the IDs and items it carries | `docs/specs/*/spec.md` (Revisions and, for new micro specs, the whole file), new `docs/specs/0NN-*/spec.md` | R14 | — | done | `f3ec6389`, `bbff2b2b`, merge `fab85005` |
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

- R1 vs R4: R1's headers name the old paths and R4's grep allowed them only in migrated bodies; R4's test now accepts those header lines (spec, Changes during r1).
- **H-1 · RESOLVED (`ab659cc5`)** · `cdfbc3e9` had removed the UTF-8 BOM from `installer/install-mag-online.iss` and the suite was red at `tests/scripts/test_install_mag.py:452` (`assert b'; i' == b'\xef\xbb\xbf'`). Cause: of the spec, the orchestrator's edit. Severity: medium. Fix: the BOM restored; HEAD is `cfdc7e77`'s bytes with only the version line changed; `test_install_mag.py` 54 passed and the full suite 0 failed.
- **H-2 · RESOLVED (`0a1f4d01`, `c0a353b3`)** · `HANDOFF.md` was not current as of the branch head (R2). Severity: low. Evidence: `:49` said 6.2.56 while `pyproject.toml` was 6.2.58 and the local-state rows described the state of two merges earlier. Fix: the state table brought to the branch head; the round-2 auditor re-read every row against the branch (101 lines, English, state only).

## Deviations accepted in the audit

None yet.

## Log

- 2026-10-25 · Revision opened on `feat/006-workflow-adoption` from `4247b06d`, worktree `.claude/worktrees/006-workflow-adoption`; owner's goal of the same day.
- 2026-10-25 · T1 assigned to dev1; T3 and T4 to dev2 in a second worktree (disjoint files). The `## Steps` index written from the pending-work inventory (46 items at `4247b06d`).
- 2026-10-25 · T1 done (dev1): six sources moved and headed, sha proofs equal for all six, row counts 5/10/26/6; the `Migrated` comment cites the last commit that changed each source (the version migrated), `Origin` the first: accepted. Spec 003 items 1 and 3 found done in code (`6df787f8`). The origin-gate test lives at `tests/scripts/test_gate_origenes.py`; pytest needs `--basetemp` on this machine.
- 2026-10-25 · T2, T5 done (dev1): renames 100%, `HANDOFF.md` 101 lines state only, milestone log sha equal, `AGENTS.md`/`MEMORIA.md` removed. T3, T4 done (dev2): 64 ADRs (29 `proposed`), `CLAUDE.md` 150 lines; merged `869e4419`. For step 3 (owner): ADR-0063 rests on a source reversed by `6401ea58`; ADR-0025 may be superseded by the branch-per-revision rule. `MEMORIA.md:39` and `layers.md:34-35` give opposite layer orders: `orchestration.md` defers to `layers.md` (T6). Step 3 drops the Dependabot item: no open PRs (`gh pr list` 2026-10-25).
- 2026-10-25 · T6 and T7 regrouped: the `src/` and `pyproject.toml` references move to T7 so the patch bump happens once, after step 0 (which also changes `pyproject.toml` and `uv.lock`) is merged in.
- 2026-10-25 · T9 done (dev2): 7 revision rows in 001–005, micro specs 007–014 (`draft`, approval at their step), every open entry at `4247b06d` plus P-104 in a `spec.md`; P-103 added to 005 r1 by the orchestrator. Step 3 also unblocks step 9 (007 carries owner choices: P-102 `concurrency`, P-035 method, P-010 public repo or paid plan). Owner items for step 3: the Authenticode certificate of 012 R1 has a cost; whether 014 also covers user-facing strings.
- 2026-10-25 · T6 done (dev1): live documents in English, `Decisions` of the migrated headers, references in tests and scripts; 259 tests of its list pass, R1 sha proofs equal, origin gate 0. `tests.yml:1` keeps the words "Siete puertas" because `tests/scripts/test_auditoria_dependencias.py:160` asserts them (CI workflows are out of scope except that comment's path). The script edits of T6 ride on T7's single patch bump. T9 merged (`fab85005`).
- 2026-10-25 · T7 done (dev2): post-PR loop reads `PROBLEMS.md` (2 tests red then green), `src/` references, version 6.2.58; merged `d48cfea7`. T8 done (dev1): 32 entries checked (27 open, 5 blocked, none closed), `PROBLEMS.md` in English with 2 `pending ID` entries (token file, invalid TOML example), `.claude` tracked config, audit status lines, `CONTRIBUTING.md` facts. Spec 007's P-104 text aligned with the entry (the `conversacion` errors come from load, not from `sh`). Left for a short follow-up: `ejecutor_python.py:33` still cites `PROBLEMAS.md`; `CONTRIBUTING.md` Quality Checks list fewer gates than `CLAUDE.md`.
- 2026-10-25 · T7/T8 follow-up (dev1): `ejecutor_python.py:33` names `PROBLEMS.md` (`1f40528a`); `CONTRIBUTING.md` Quality Checks list the seven gates of `CLAUDE.md` §5 (`7c09fccf`). Step 0's developer stopped without a final report after its last commit `70c570e0`; T10's suite covers every step 0 commit and the step 0 PR runs the CI.
- 2026-10-25 · T10 early run on `d862c283` (dev2, read-only): suppressions, format, lint, ty, `mag capas`, canvas (862 tests), dependencies (0 advisories) and the origin gate green; suite 6196 passed, 4 failed, 16 errors, 4 skipped (15 min 46 s). The 4 failures come from step 0's `70c570e0`: the version moved in `pyproject.toml` only (`test_version_unica.py`, 3; T7 repeated it at 6.2.58) and `fastmcp` 3.4.10 is a metapackage over `fastmcp-slim` (`test_dependencias_usadas.py`, 1). Being fixed on the step 0 branch; then merged here and the version sources aligned to 6.2.58. The 16 errors (`test_vendor_superficies.py`) and 4 skips (`test_ci_scripts.py:59`) are P-104 / no `sh` on this workstation's PATH; the CI runner has it.
- 2026-10-25 · Audit round 1 (general subagent, clean context, 26 probes, full suite once): does not close. R1, R3–R7, R13, R14 meets; R2 partial (H-2); R8 does not meet (H-1). Suite on the audited head: 1 failed, 6188 passed, 4 skipped, 27 errors (16 errors and 4 skips are P-104, `sh` not on this workstation's PATH; 11 errors of `test_automat_servicio` were reproduced by the auditor as an artifact of concurrent `uv run --locked --refresh` calls during the run, not a defect). Other gates green: canvas 862 tests, dependencies 0 advisories, ruff/ty/mag capas/origin gate/uv lock --check. GGA not run: the verdict leaves open findings. Findings H-1 and H-2 in Spec problems.
- 2026-10-25 · H-1 resolved (`ab659cc5`): the Inno script has its BOM again, HEAD is `cfdc7e77`'s bytes with only the version line, `test_install_mag.py` 54 passed. H-2 resolved (`0a1f4d01`, `c0a353b3`): `HANDOFF.md` is current at the branch head; the round-2 auditor re-read every state row against the branch.
- 2026-10-25 · Audit round 2 (`general` subagent, clean context, 26 probes): **closes**, 0 findings. Suite on HEAD: 6200 passed, 4 skipped, 16 errors (P-104), 0 failed. GGA not run: no `.gga`. Round 1 (26 probes) did not close: H-1 and H-2, both fixed by the correction round. Verdict per requirement in `spec.md`.
- 2026-10-25 · Revision closed with `spec-close` items 1-7. The revision's status is `closed` and the spec stays `in progress`: r2 and r3 are still to be opened. Per the owner's decision there is one PR per revision, so items 8 and 9 run for r1, after the approval.
- 2026-10-26 · Step 1 closed: PR #32 merged into main (PR #32, the seven gates green) under the owner's delegation to merge green PRs of approved specs. main moves to the merge commit.
- 2026-10-27 · Step 6 closed: revision r2 of spec 001 done and audited (closes with no findings), PR #35 open and green on the seven gates and merged into this branch by the orchestrator under the owner's delegation.
- 2026-10-28 · Step 2 closed: revision r1 of spec 006 merged into main as **PR #33** (all seven gates green: the P-105 probe race, the runner PowerShell probe of P-104, the 9 advisories published after the audit plus deepmerge, the Inno BOM and the canvas steps test). main carries docs/specs/, CLAUDE.md, the 64 ADRs, PROBLEMS.md, .claude/handoff.json, the CI slot and version 6.2.60.
- 2026-10-29 · Steps 2, 4 and 6 closed (PR #33, #36 and #35, all merged into main by the orchestrator under the owner delegation); step 5 in progress (revision r3: the five code fixes and the nine gates green, the audit's correction round done, pending the audit's second round and its PR); step 7 in progress (spec 004 r2: T1, T2 and T3 part 1 done, its gates green except the dependency audit whose advisories main already fixed).
- 2026-10-30 · Step 5 closed: PR #37 (spec 006 r3) merged into `main` as `95848411` by the orchestrator under the owner delegation. Step 7 in progress and finished in code (spec 004 r2: T1, T2 and T3 done, its audit's round 1 fixed and round 2 closed; its PR waits for the push, which this session could not do). Step 13 in progress: the draft of spec 013 refreshed with P-034 measured at `95848411` (`7126a4c3`), awaiting the owner's approval.
- 2026-11-01 · Step 7 closed: PR #38 (spec 004 r2) merged into `main` as `6135dcae` by the orchestrator under the owner delegation, green on its PR head's CI (run `41238632158`, the suite 6261 passed and 0 skipped on the runner; the push run on the merge commit itself failed one test of the fake Ollama, which PR #39 fixed) and the worktree and branches removed afterwards. The accumulated small fixes landed as PR #39 (`26446a9e`): the example ladder valid again, P-104's `sh` half fixed, the fake Ollama of the installer's simulated F6 served one thread per connection after it made the CI of `main` red, and `HANDOFF.md` brought to that state. Step 13 stays in progress: the refreshed draft was re-verified against `26446a9e` (the six packages still have no production caller, 27 files and 4457 lines) and no revision r1 work is open, because the owner's approval and the ADR decisions of step 3 have not arrived.
