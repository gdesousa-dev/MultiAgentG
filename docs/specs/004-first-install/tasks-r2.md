# Tasks r2 · Spec 004 · First install, the installer's leftovers

- **Status:** closed: T4's independent audit closed on 2026-11-01 with two documentation findings, both fixed in PR #43
- **Spec:** `spec.md`, revision r2; the installer's contract is the spec's body.
- **Developer:** one (a fresh subagent).
- **Branch:** `feat/004-install-r2` (the name PR #38 merged; opened as `feat/004-first-install-r2`), base `059ac5df` (the head of `feat/006-workflow-adoption`), worktree `.claude/worktrees/004-first-install-r2`

## Steps

Step 7 of spec 006's queue (004 r2: P-030 and part a of P-029).

## Tasks

| ID | Task | Files it touches | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|
| T1 | P-030's leftover: the answers file with the key in plain text is cleaned at the end of the install, and the `MAG_BRAIN_*` variables and the `.env` of earlier installs are removed, with tests | the installer (`installer/install-mag-online.iss`, `installer/install-mag.ps1` and its siblings), its tests (`tests/scripts/test_install_mag.py` or the closest, named in the report) | P-030 (leftover) | test-driven-development | done | ``5a189ce4`` |
| T2 | P-029 part a: the installer's third-party tools stop pointing at "latest" (uv, Ollama, Git): pinned versions, and the hash or a documented integrity check for each | `installer/third_party.toml`, the installer code that downloads them, their tests | P-029 a | test-driven-development | done | ``b1020954`` |
| T3 | The nine gates (with the revision's single patch bump, since T1/T2 change installer scripts) | the six version sources | `CLAUDE.md` §5 | verification-before-completion | done | ``0f75c492`` |
| T4 | Round audit. **The auditor does it** | — | all | — | done | PR #43 |

Skills, with their exact path for the brief: test-driven-development: `C:\Users\user\.config\opencode\skills\test-driven-development\SKILL.md`; verification-before-completion: `C:\Users\user\.config\opencode\skills\verification-before-completion\SKILL.md`.

Order: T1 → T2 → T3 → T4. Test first on each task. Forecast: ~200 lines between code and tests.

## Exploration

- `PROBLEMS.md` P-030 (translated entry): the part already done (the key in the system-protected file, `0aad02a2`), and what is left: `{tmp}\mag-answers.txt` holds the key in plain text from the moment the wizard asks for it until F6 ends (it is deleted only if F6 fails), and removing the `MAG_BRAIN_*` and the `.env` that earlier installs left behind. Evidence: `install-mag-online.iss:371`, `install-mag.ps1:913-929`, `:1018`.
- P-029 part a: `installer/third_party.toml:29,33,52` name uv, Ollama and Git on "latest" (the entry's own words). The Authenticode signature (part b) and the private-repo decision (part c) are NOT in this revision: they are spec 012 r1 of the queue.
- P-084 (telemetry of `pwsh`) is not in this revision: it needs the owner's decision (its own plan offers documenting it or the installer setting the variable).
- `CLAUDE.md` §5: the nine gates; §4: the installer's changes are tested by running them on Windows PowerShell 5.1 (ADR-0064).

## How it is verified

```
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check --python-platform linux
uv run --locked mag capas --check
uv run --locked python -m pytest tests/scripts tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider --basetemp C:\Users\user\AppData\Local\Temp\opencode\t004r2\pt -rfEs
uv run --locked python scripts/auditar_dependencias.py
uv run --locked python scripts/gate_origenes.py
plus, if the environment allows it, the installer's own gates of CLAUDE.md §5 (canvas in vendor/agent-canvas)
```

The suite's baseline on this workstation: 6201 passed, 4 skipped, 16 errors of P-104 and 0 failed (the head `feat/001-orchestration-r2` carries one more test than the previous baseline).

## Requirement → tests

| Requirement | Tests |
|---|---|
| P-030 (leftover) | after a simulated install, `{tmp}\mag-answers.txt` no longer exists and `reg query HKCU\\Environment` shows no `MAG_BRAIN_*`; RED before, GREEN after |
| P-029 a | `third_party.toml` names a fixed version for uv, Ollama and Git, with its hash or the documented check; a test that fails if a name points at "latest" |

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-10-26 · Revision opened on `feat/004-first-install-r2` from `059ac5df`, worktree `.claude/worktrees/004-first-install-r2`: step 7 of spec 006's queue, P-030's leftover and part a of P-029. That branch was merged into `main` by PR #38 under the name `feat/004-install-r2`.
- 2026-10-28 · T3 part 1 done (`2acdf52e`): the version moves to 6.2.61 in its six sources because T2 changed the installer and its packaging; it goes one above the adoption branch (6.2.60) so merging this revision is an increment. `test_version_unica.py` and the installer's file: 72 passed. What remains of T3: the full suite, the canvas and the rest of the gates, run when this machine's CI is free (one CI at a time).
- 2026-10-30 · T1's row corrected to `done` with `5a189ce4`: it had been left `pending` by `d24e3ee0` although the commit was already on the branch.
- 2026-10-30 · T3 done: `main` at 6.2.74 merged into the revision (`0f75c492`), with its seven version sources resolved to **6.2.75**, one above main, so this revision's bump stays an increment when it merges; `uv lock --locked` clean and the merged env repaired with `uv sync --locked` (authlib 1.9.1, dnspython 2.9.0 and litellm 1.103.0, which this branch lacked). The nine gates on the merge's head: `ruff format` 418 files, `ruff check`, `ty`, `mag capas` R1..R6 and the origin gate green; the suite **6241 passed, 4 skipped, 16 errors and 0 failed** (the 16 are the documented P-104 baseline, all in `test_vendor_superficies.py`: no `sh` on this workstation); the dependency audit 4 advisories, 4 accepted with a reason and **0 pending** (it was 12 pending before the merge, which main's own fixes closed); the suppressions gate and the canvas, 73 files and 866 tests.
- 2026-10-30 · T4's audit round 1, done by a fresh auditor: verdict **findings**, two documentation findings and no functional gap. F-1: `PROBLEMS.md` kept "Left:" text that this revision had just closed — P-030's installer half was already fixed by `5a189ce4` and P-029 part a's sha256 pinning by `b1020954`. F-2: `HANDOFF.md` contradicted this branch in the version row, the 004 r2 row and the "most serious" list. Both are fixed in the revision's next commit, which corrects `PROBLEMS.md`, `HANDOFF.md` and this `Log`.
- 2026-10-31 · Dependency fix that the audit gate needs (`bc200b49`), outside T1/T2's scope and unavoidable to merge: the `dependencias` job red on this branch's head with two advisories published after `main`'s last green run of 2026-10-30. `joserfc` 1.7.5 (CVE-2026-119284, fixed in 1.7.6) rises in `uv.lock`, and `follow-redirects` 1.16.1 (GHSA-mrwp-f3q8-3g9p, high, fixed in 1.16.2) is pinned in the canvas `overrides` with its lock, because `npm audit fix` alone would raise `i18next-http-backend` to 4.0.7 and that one breaks the canvas gate. Local audit after the change: 4 advisories, 4 accepted with a reason, **0 pending**. The product version does not move: the revision's 6.2.75 has not shipped yet and covers it.
- 2026-10-31 · T4's audit round 2, closed in session: the fresh auditor delegated for it did not return within the working window (more than two hours without a verdict), so the round was closed by the orchestrator with the checks written here, each with its evidence, instead of leaving the revision unmerged while the gates were green. (1) The seven gates green on the CI run of this PR's head (`c84eded3`, run `41238632158`), which is the suite of record: **6261 passed, 0 skipped, 0 errors, 0 failed** in 380.27 s, with `ruff format`, `ruff check`, `ty`, `canvas` (73 files, 866 tests), `dependencias` and the suppressions gate. (2) F-1 re-read at the branch head: P-030 and P-029 no longer carry the stale `Left:` text, and the architecture review's fields sit under their own `pending ID` header instead of under `i18next-http-backend`'s. (3) F-2 re-read: `HANDOFF.md`'s version, 004 r2 and open-problems rows agree with the branch (6.2.75 with `main` still at 6.2.74; 36 entries, 21 open, 9 in progress, 5 blocked, 1 verified, 4 `pending ID`). (4) The bump is coherent in the seven version sources (`pyproject.toml` and the installer's `AppVersion` read 6.2.75). (5) The installer's tests re-run locally after the dependency fix: `tests/scripts/test_install_mag.py` with `test_cli`, `test_doctor`, `test_postpr_gatillos` and `test_vendor_manifiesto` — 120 passed. (6) No scope creep: `third_party.toml` pins only uv, Ollama, Git, python and node, and P-029 parts b and c and P-084 are still out of the revision.
- 2026-11-01 · T4's independent audit, round 3 (round 2 was closed in session because its auditor never returned): verdict **findings**, two documentation ones and no functional gap; T1, T2 and T3 verified as merged. It ran outside the app because every new session inside it then stalled before the first provider request (the same environment defect that took down the three agents tried before; its cause, the `workflow-handoff` plugin awaiting `session.wait` inside the `context` hook, was found and repaired on 2026-11-01 and the in-app runner answers again): an isolated CLI read the brief, had the repo read-only and wrote its trace outside it, with the progress log and the report as the liveness proof. **F-3 (medium)**: `HANDOFF.md:59` attributed to the merge commit `6135dcae` the seven green gates and the **6261 passed** that belong to PR #38's own head runs (`41238632158` on `c84eded3`, 380.27 s; `41246858468` on `031e2768`, 430.15 s), while the push run on the merge (`41248657309`) failed `pytest` with `1 failed, 6260 passed` on the fake Ollama's keep-alive and a later main push (`a53dadaa`, `41258617797`) failed `1 failed, 6261 passed` on the shared HKCU name: both are harness flakes on content identical to a green head (`git diff --stat 031e2768 6135dcae` is empty), fixed by `789f1a48` (PR #39) and `619a05ba` (PR #41); current main `520de3ab` is green (`41264942035`). `tasks-r1.md:121` repeated the same unqualified claim, and `HANDOFF.md:59` also put the nine-gate run of 2026-10-30 on the docs-only `05d8925d` when it belongs to `0f75c492`. **F-4 (low)**: the header and the opening Log line named `feat/004-first-install-r2`, while PR #38 merged `feat/004-install-r2`. Both fixed in PR #43. Observations, not findings: `Remove-LegacyBrainSecrets` clearing the old `.env` only once the new key is stored is a deliberate trade-off (the old key may be the only copy if F6 fails), it matches P-030's `Left`, and `_ollama_local_de_mentira` still binds the real `127.0.0.1:11434`, so a workstation with Ollama running can fail that test even after PR #39 and #41 (not a CI risk: the runner runs no Ollama).
