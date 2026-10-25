# Design · Spec 006 · Workflow adoption

- **Patterns:** none: r1 reorganizes documents and configuration and adds no code structure (R13 is a one-line change inside an existing adapter). r2 writes the profile with `patterns: ["layers"]` (owner, 2026-10-25, review I-18).

## The problem

The spec says what the repo must look like; whoever implements would otherwise have to guess the number of each spec, the header format, the rows of each tasks file, where each part of `AGENTS.md`, `HANDOFF.md` and `MEMORIA.md` goes, the new name of each document, which tests, code lines and scripts cite them, and in what order the commits go so that `git log --follow` and the sha proofs keep working.

Line numbers below are at `1211dfeb`; the spec's first commit re-states them at the base commit (spec, "Depends on").

## How it is solved

### Migration map (R1)

Numbered by the first commit that added the file (`git log --follow --diff-filter=A`).

| NNN | Folder | Source (first commit) | Becomes | Spec status | Tasks |
|---|---|---|---|---|---|
| 001 | `001-orchestration` | `docs/plans/PLAN-ORQUESTACION.md` (`6c1ddc39`, 2026-09-17) | `spec.md` (the product contract `AGENTS.md:27` cites) | in force | none; its r1 Revisions row reads `Tasks: — (slice table in §8 of the body)`, `Status: done` |
| 002 | `002-post-pr-loop` | `docs/superpowers/specs/2026-09-26-loop-post-pr-design.md` and `docs/superpowers/plans/2026-09-26-loop-post-pr.md` (`ac7256c4`, 2026-09-26) | `spec.md` and `tasks-r1.md` | implemented | one row per `### Task N` (5); `closed` if every row is `done`, otherwise `open` |
| 003 | `003-product-parity` | `docs/superpowers/plans/2026-09-27-paridad-fase2.md` (`f5418d41`, 2026-09-27) | micro `spec.md` + `tasks-r1.md` | approved | one row per numbered backlog item (10); `open` |
| 004 | `004-first-install` | `docs/plans/PLAN-PRIMERA-INSTALACION.md` (`75162643`, 2026-10-05 09:27) | micro `spec.md` + `tasks-r1.md` | approved | one row per lettered item (A1–A7, B1–B7, C1–C6, E1–E5) and one row for D; block A per its "Hecho" marker, the rest checked against the code; `open` |
| 005 | `005-automations` | `docs/plans/PLAN-AUTOMATIZACIONES.md` (`6401ea58`, 2026-10-05 14:27) | micro `spec.md` + `tasks-r1.md` | implemented | one row per §7 risk (6), `done` only if the risk's P-ID is closed; `open` while any row is pending |
| 006 | `006-workflow-adoption` | this spec | `spec.md`, `design.md`, `review-r1.md`, `tasks-rN.md` | — | — |

Task rows: status `done` only with evidence (path:line, commit or PR); otherwise `pending` with what is missing.

### Header blocks (R1)

On top of every migrated file; the body follows unchanged after the `---` line.

```markdown
<!-- Migrated on <date> from <old path> (commit <sha>); body unchanged. -->
# Spec NNN · <English title>            (or: # Tasks r1 · Spec NNN · <English title>)

- **Status:** <spec status, or for tasks: open / closed>
- **Approval:** <owner, date and quote if recorded; else "not recorded (pre-workflow)">
- **Origin:** <old path>, first commit <sha> <date>
- **Decisions:** <ADRs of R5 it relies on, or "none recorded">

## Revisions                             (spec only)
| Rev | Date | What it delivers or changes | Tasks | Status |

## Tasks                                 (tasks only)
| ID | Task | Status | Evidence |

---
```

The `<…>` above are filled in; none may remain (R1 test).

**Micro spec** (003, 004, 005): one English page with the header block minus its `<!-- Migrated … -->` line, whose `Origin` field reads `written on <date> from <plan path>; nothing in it is new`; then Revisions (r1 → `tasks-r1.md`), Why and Requirements taken from the plan, Out of scope, Final validation. It invents nothing: what the plan does not say is not written. The plan's body goes, unchanged, under the header of `tasks-r1.md`.

### Root and history (R2)

| Today | Goes to |
|---|---|
| `AGENTS.md` §0, §8, §9 | dropped: the global `CLAUDE.md` holds them (the rule table says so) |
| `AGENTS.md` §1, §4, §5, §7, gates of §2/§3 | `CLAUDE.md` (R3) |
| `AGENTS.md` §2/§3 workflow rules | dropped: replaced by the hybrid workflow (rule table, reason "contradicts the workflow") |
| `AGENTS.md` §6 closed decisions | ADRs (R5); `CLAUDE.md` points to the ADR index |
| `HANDOFF.md` §1, §2, §10, §11, §12 | `HANDOFF.md` rewritten: where each thing is, current state, next step |
| `HANDOFF.md` §3, §4 (the 21 environment traps), §7 | `docs/guides/environment-and-tests.md` (English) |
| `HANDOFF.md` §5, §6, §8 | dropped (duplicates of `AGENTS.md`) |
| `HANDOFF.md` §9 debt | `PROBLEMS.md` entries if they are problems with evidence (R7), else dropped |
| `MEMORIA.md` "Estado actual", "Siguiente paso", "Deuda / trampas" | `HANDOFF.md` if still true, else dropped |
| `MEMORIA.md` "Modelo de orquestación" | `docs/architecture/orchestration.md` (English) |
| `MEMORIA.md` rules (`:85-88` zero skipped tests, `:251-253` installer tested on Windows PowerShell 5.1, and any other stated as a repo rule) | `CLAUDE.md` (R3 rule table) |
| `MEMORIA.md` decisions (`:47-253`) | ADRs (R5) |
| `MEMORIA.md` "Log de hitos" (`:264-370`) | `docs/history/milestones-2026.md`, body unchanged under a one-line English header |
| `docs/auditoria/*` | `docs/audits/*` by folder `git mv`; after R7, a first line `> Status (<date>): finished audit of 2026-09-30; open findings tracked in PROBLEMS.md as <IDs>.` listing only IDs still in `PROBLEMS.md` |

### `CLAUDE.md` outline (R3)

1. Preamble: rules only; state in `HANDOFF.md`, problems in `PROBLEMS.md`, decisions in `docs/adr/`; step 1 of every session is reading `HANDOFF.md`.
2. What this repo is (two lines) and its document map (question → file).
3. How we work: the hybrid workflow as applied here (specs in `docs/specs/NNN-name/`, branch per revision `feat/NNN-name[-rN]`, worktrees under `.claude/worktrees/`, Conventional Commits in English citing problem IDs, one PR per spec revision opened with the owner's approval, the owner decides the merge, never `--amend` or rebase of published work), plus the Language rule: documents, commits and new comments in English; migrated bodies, history, audits and the third-party header line stay as written.
4. Architecture: the layer rule and "a new module declares its layer before it is written"; pointer to `docs/architecture/layers.md`.
5. Code rules: Python 3.14, no `from __future__ import annotations`, no suppression comments, names imported for real, tests red before and green after, zero skipped tests, the installer tested on Windows PowerShell 5.1, the code-origin rule with its legal exceptions, and the version bump of `CONTRIBUTING.md:66` (comment-only edits in runtime code included, owner 2026-10-25).
6. Gates: the seven gates with their exact commands (the suite command included; the suppressions gate as the `git grep` of `.github/workflows/tests.yml:52`, which passes on exit 1) and the environments table; pointer to `docs/guides/environment-and-tests.md` and `docs/guides/runner.md`.
7. Security: the repo-specific points not covered globally (loopback default, auth always on, no third-party telemetry), each as a pointer to its ADR.
8. Definition of done.

The origin gate scans it: none of the words or brand names its list blocks (`scripts/gate_origenes.py:16-37`).

### Renames and every reference to them (R4)

| Old | New |
|---|---|
| `docs/ARCHITECTURE_LAYERS.md` | `docs/architecture/layers.md` |
| `docs/ENTORNO-Y-PRUEBAS.md` | `docs/guides/environment-and-tests.md` |
| `docs/RUNNER.md` | `docs/guides/runner.md` |
| `PROBLEMAS.md` | `PROBLEMS.md` (R6) |

**Tests that assert document content**, each updated in the commit that rewrites the text it checks, asserting the same fact in English:

- `tests/scripts/test_workflow_canvas.py:76-89`: the "seven gates" count moves from `AGENTS.md` to `CLAUDE.md`; the heading of the gates section in the environment guide; `canvas` and `24.14.1` in the runner guide.
- `tests/multiagentg/test_capas.py:3` and `:121-133`: layer names, the depth chain, "dependencies point downwards".
- `tests/scripts/test_runner_propio.py:192`, `tests/scripts/test_telemetria_powershell.py:164`, `tests/scripts/test_workflow_loop_post_pr.py:199`.
- `tests/multiagentg/test_plan_dice_lo_que_hay.py:12`: follows `docs/specs/001-orchestration/spec.md` in R1's header commit; its assertions do not change (the body is unchanged).
- `tests/multiagentg/test_avisos_de_terceros.py` keeps its Spanish header check (out of scope) and its check that `THIRD_PARTY_NOTICES.md` exists.

**Other references** to moved or retired documents, updated to the new place (list at `1211dfeb`; the R4 `git grep` is the closing check, and any hit it finds beyond this list is updated too):

- `docs/ARCHITECTURE_LAYERS.md`: `src/multiagentg/infrastructure/api/server.py:111`, `src/.../layers.py:5,614,641`, `tests/multiagentg/test_ui_vendored.py:114`.
- `docs/RUNNER.md`: `scripts/instalar-runner.ps1:18`, `.github/workflows/tests.yml:1` (comment only).
- `docs/plans/PLAN-AUTOMATIZACIONES.md`: `pyproject.toml:88`, `src/multiagentg/infrastructure/automatizaciones/__init__.py:6`, `guiones.py:13`, `tests/multiagentg/test_vendor_manifiesto.py:53,118`.
- `AGENTS.md §8`: `tests/multiagentg/test_bench_cli.py:196`, `test_bench_tareas.py:224`.
- `HANDOFF §4`: `tests/multiagentg/test_context_repomap.py:482`, `test_vendor_manifiesto.py:42,70`; `HANDOFF §7`: `bench.py:57`.
- `MEMORIA.md`: the line printed by `scripts/final_validation.ps1:48` names `HANDOFF.md` instead (printed text only).

No code behavior changes except R13. The commits that touch `src/` or `pyproject.toml` bump the patch version and update `uv.lock` (R13, `CONTRIBUTING.md:66`).

### ADRs (R5)

`docs/adr/NNNN-title-in-kebab-case.md`, numbered in the date order of the decisions (undated: the date of the first commit that added the line, marked "first recorded"), starting at 0001. Each has Context (the problem of the time, from the source), Decision, Consequences, Alternatives discarded (only if the source names them; else "not recorded"), Sources (`MEMORIA.md:<line>` or `AGENTS.md:<line>` at the base commit, plus commits or PRs the source cites). The source's wording is translated, not improved: nothing is added that the source does not say. The decision revoked on 2026-09-22 ("the installer does not install third-party CLIs") is written as `superseded` by the one that replaced it.

### Configuration (R6)

`.gitignore`: line 2 `.claude` becomes `.claude/*`, followed by `!.claude/handoff.json` and `!.claude/architecture.json`.

`.claude/handoff.json`:

```json
{
  "//": "Handoff guard of another-project: the handoff sheet and the open tasks of the specs.",
  "handoff": "HANDOFF.md",
  "tasks": "docs/specs/*/tasks-r*.md",
  "threshold": 800000,
  "max_lines": 200,
  "origin": "spec 006 r1",
  "description": "MultiAgentG state"
}
```

`PROBLEMS.md` header:

```markdown
# Open problems

> Only unresolved problems. When one is fixed and verified,
> its entry is deleted and the fix commit cites its ID.
> Next ID: P-NNN
> ID rule: IDs are taken on main only. A branch that adds an entry writes "pending ID" until it merges.
```

Entries: `## P-NNN · <title>` or, new on a branch, `## pending ID · <title>`; fields `Severity, Status, Found, Evidence, Plan, Verification`; bodies translated. Every extra `Más evidencia` field (`PROBLEMAS.md:164` and `:255`) is folded into its entry's `Evidence`.

### Post-PR loop (R13)

`infrastructure/postpr/tareas.py:8` gets `PROBLEMS.md` in its tuple of state files, next to `PROBLEMAS.md`; when both exist, both are read and an entry ID read twice is kept once. The new test in `tests/multiagentg/test_postpr_infra.py` is written first and fails on the current code.

### r2 (R9–R11)

The profile is written from `docs/architecture/layers.md` §1 and §5: one zone for `src/multiagentg` with the four layers in depth order and the external packages R4 bans for `domain` and `application` as `forbidden`; `patterns: ["layers"]`; `commands.verify` from `CLAUDE.md`; `vendor/` is outside every zone. The review is run with the `architecture` skill in review mode over the whole repo; the report follows the web's `plan-vs-code.md` format (one row per rule-and-area pair, `PC-NN` IDs; size counts lines and files). The owner's decisions are written in the report with their date before the ADRs are drafted.

## Order of operations

1. Step 0 (not this spec): the pending work of `chore/informes-y-traspaso-ch0rwt` merged into `main`.
2. Branch `feat/006-workflow-adoption` from `origin/main` (the base commit), worktree `.claude/worktrees/006-workflow-adoption`; the spec folder committed first with its line numbers re-stated at the base commit (`docs(specs): spec 006, workflow adoption`).
3. R1: commit 1 `git mv` of the six sources only; commit 2 header blocks, micro specs, task tables and the path in `test_plan_dice_lo_que_hay.py`.
4. Renames: one commit `PROBLEMAS.md` → `PROBLEMS.md`, content unchanged; then one commit with the three R4 `git mv` and nothing else.
5. R5 ADRs and `docs/adr/README.md`; then the `Decisions` field of each migrated header filled with the ADRs it relies on (a separate commit); R2 root and history moves (`AGENTS.md` and `MEMORIA.md` removed only once their content is in place).
6. R3 `CLAUDE.md`; R4 rewrites, each with its tests and references; R13 fix with its test and version bump; R6 content and configuration; R7 problems; then the audit status lines (R2).
7. R8 gates, audit, the r1 PR with the owner's approval. r2 and r3 follow the same steps on their own branches, each with its PR.

## Design decisions

- `PLAN-ORQUESTACION.md` becomes a `spec.md`, not a `tasks-r1.md`: `AGENTS.md:27` and `:119` cite it as the product contract and its body is mostly requirements; the slice table stays in the body.
- The environment traps move to the environment guide, not to `CLAUDE.md`: they are 117 lines of facts, and `CLAUDE.md` holds rules (ADR 0001 point 62).
- `AGENTS.md` is retired rather than kept beside `CLAUDE.md`: two rule files drift, and the platform retired it the same way. Product code that reads `AGENTS.md` in a target repo (`infrastructure/reglas.py:41`) is not affected: it reads the repo the agent works on.
- Renames go in their own commits before any rewrite so `git log --follow` and the sha proofs hold (web spec 011, learning 2).
- `tareas.py` keeps reading `PROBLEMAS.md`: the owner's bot and mobile repos still use that name.
- No repo `.claude/git_guard.json`: the global guard already covers what the repo needs.
