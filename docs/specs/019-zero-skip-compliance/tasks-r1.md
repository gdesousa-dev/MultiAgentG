# Tasks r1 · Spec 019 · Zero-skip compliance

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; fixture semantics, prerequisite guards and CI provisioning are one verification behavior
- **Branch:** `feat/019-zero-skip-compliance`, explicit base `origin/main` at `213e484235abb538c33835e6c0a2931a3972b9ea`, worktree `.claude/worktrees/zero-skip-compliance`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Remove all current scenario/package/tmux skips without losing assertions; provision pytest's Canvas package; document prerequisites and bump version | `tests/multiagentg/test_headless_run.py`, `test_vendor_conversacion.py`, `test_vendor_sesion_restaurada.py`, `test_vendor_canvas_skills.py`; `.github/workflows/tests.yml`; `tests/scripts/test_workflow_canvas.py`; `docs/guides/environment-and-tests.md`, `CLAUDE.md`, `HANDOFF.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | CI workflows and the scripts they call, Dependencies, Cross-cutting configuration | R1–R6 | test-driven-development, work-unit-commits | done | e90287de |
| T2 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | done | 692ee787 |

Skills for the brief: `superpowers:test-driven-development`, `work-unit-commits`.

Order: T1 is the only implementation unit and includes tests, documentation and release surfaces. Forecast: about 450 written lines, slightly above the indicative 400 because the three tmux consumers and workflow regression require separate guards; no assertion is removed to fit.

## Exploration

- `test_headless_run.py:163-238` has one parameterized fixture and six skip-only combinations; preserve 14 test-body assertions plus the shared probe assertion.
- `test_vendor_conversacion.py:334-337` and `test_vendor_sesion_restaurada.py:352-369` contain the other two tmux guards.
- `test_vendor_canvas_skills.py:279-298` needs @openhands/extensions provisioned, not a weaker hash assertion.
- `tests/scripts/test_workflow_canvas.py` owns tests.yml; `test_ci_scripts.py` and loop-post-pr tests are not its surface.
- Review r1's 2 blocks, 6 important and 1 minor are all applied.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_headless_run.py tests/multiagentg/test_vendor_conversacion.py tests/multiagentg/test_vendor_sesion_restaurada.py tests/multiagentg/test_vendor_canvas_skills.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/scripts/test_workflow_canvas.py tests/multiagentg/test_headless_run.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | none beyond existing prerequisite boundaries | Missing-tool fail-before-subprocess probe and source/package preservation checks |
| API contract | none in this repo | none |
| Dependencies | `pyproject.toml`, `uv.lock`, locked Canvas package | `uv lock --check`, dependency audit, `npm ci` in vendor/agent-canvas and hash-test execution |
| CI workflows and scripts | `.github/workflows/tests.yml`, version fixture | `tests/scripts/test_workflow_canvas.py`, release/version tests, suppressions and AST duplicate-name scan |
| Cross-cutting configuration | tmux/Node prerequisites and product version | `command -v tmux`, `tmux -V`, three-file Linux pytest command, version checks and Cargo metadata |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite or weaken assertions to make it pass. CI supplies the JUnit skipped total; real-Linux prerequisite evidence is recorded separately.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Three explicit headless node IDs: three passed, zero skipped; original assertion diff |
| R2 | AST no-skip guard, missing-tmux fail-before-subprocess probe and real-Linux three-file run |
| R3 | Pytest-only Node/npm conditions, pins, directory and order; Canvas hash assertions execute |
| R4 | `git diff --unified=0` assertion inventory and collection totals |
| R5 | Next-free version, lock/release tests and installer BOM |
| R6 | Final CI/JUnit totals, exact SHA/capas and HANDOFF evidence |

## Open problems folded in

None related: ADR-0026 and the completion condition own this work; P-124 remains the separate parity tracker.

## Spec problems

- SP-1 · Restored-session auto-title persistence race — **fixed in `e90287de`**. Linux was RED with
  `1 failed, 36 passed` and `title: null`; after the first-process persistence wait, the focused test
  passed and the complete three-file rerun reported **37 passed, zero skipped**.
- SP-2 · Linux conversation-policy acceptance — **resolved in delivery 3, no repository change**.
  Delivery 2's CRLF-stdin invocation reported **3 failed, 34 passed**. Delivery 3 reproduced **3 failed**
  and proved that the transport appended `\r` to the Linux basetemp, splitting protected absolute paths
  into two shell operands. Direct WSL argv produced focused **3 passed** and final **37 passed, zero
  skipped** on `975c0733`; original assertions and product policy remained unchanged.
- SP-3 · Final CI JUnit aggregate evidence — **aggregate generation fixed in `cc248bff`; final acceptance
  carried by H-6**. Round-2 run `49194842709` printed `tests=8181 failures=1 errors=0 skipped=0` from its
  generated XML even though pytest failed. A qualifying green final-head record remains required.
- H-1 · The green round CI is not valid for the audited HEAD — **closed by audit 2; red outcome carried by
  H-5**, high; audit-2.md. Run `49194842709` applies to `2660e861` through the docs-only
  reuse rule, but applicability does not make its red pytest result acceptable.
- H-2 · R6 generated JUnit aggregate totals are absent — **closed by audit 2; durable final record carried
  by H-6**, high; audit-2.md. The publish step now preserves all four XML totals.
- H-3 · D2 mutation inventory omits locked `npm ci` and the no-skip/no-xfail AST guard — **closed by audit
  2**, high; audit-2.md. Delivery 4 and independent auditor mutations prove both classes.
- H-4 · Real-Linux acceptance evidence is incomplete in HANDOFF — **closed by audit 2**, low;
  audit-2.md. HANDOFF records the exact environment, command, exit 0 and 37 passed summary.
- H-5 · Round-2 CI is red on restored-session continuation — **fixed locally in `ca46d467`**, high;
  audit-2.md. The real probe showed the running event before the API/base-state snapshot.
  It now waits for that event and the command observation; the running assertion remains unchanged.
  Delayed/normal probes passed, both synchronization mutations failed as required and final Linux passed.
- H-6 · HANDOFF has no final CI/JUnit acceptance record — **open**, low; audit-2.md and
  ADR-0084. Before final CI, HANDOFF links the
  stable tracker PR. Its exact-head checks publish final SHA/run/console/JUnit evidence and the PR records
  same-SHA capas; no post-green HANDOFF commit is needed.
- H-7 · Mutation proof omits ambiguous and unsupported JUnit aggregate validation — **fixed locally in
  `01a2c357`**, high; audit-2.md. Both current-behavior tests passed before any code change;
  accepting multiple aggregates or an unsupported root then produced independent failing mutation receipts.
- H-8 · PR1 Canvas skill probes time out and lose their output file — **fixed locally in `e9427073`**, high.
  The integration probe now has a 60-second scheduling budget while the vendor's production 10-second default
  stays unchanged. Direct denial/file-effect guards expose timeout and missing output at their origin.
- H-9 · PR1 CodeMode tests leave subprocesses running — **fixed locally in `de7cc2de`**, high. Cleanup kills
  and waits again after the first bounded wait expires. Real-Node regression proves the owned child is reaped,
  pipes close and an unrelated test-owned process survives. All eight release surfaces are 6.2.200.
- H-10 · PR1 ACP gate probe omits `mcp_admitido` — **fixed locally in `a2f26cd6`**, high. MCP scenarios no
  longer execute unrelated turns, partial/non-final child results raise with stderr, and only a real protocol
  `RequestError` becomes denial; no fabricated `False` remains.

## Deviations accepted in the audit

None.

## Review ledger

Round 4 of 5

H-1 | high | fixed | audit-2 | Exact-SHA/docs-only reuse is valid; red outcome was tracked by H-5.
H-2 | high | fixed | cc248bff | Generated XML totals publish on every pytest result; final record is H-6.
H-3 | high | fixed | cc248bff | Delivery and auditor mutations prove npm-ci and skip/skipif/xfail guards.
H-4 | low | fixed | 69e8cdef | HANDOFF records direct-argv Linux acceptance with exact environment and exit.
H-5 | high | fixed | ca46d467 | Probe observes the live running event and command result; assertions unchanged, mutations red.
H-6 | low | open | final tracker | ADR-0084 PR-linked exact-head CI/JUnit/capas receipt; no post-green HANDOFF commit.
H-7 | high | fixed | 01a2c357 | Ambiguous-aggregate/unsupported-root tests pass; both acceptance mutations fail and revert.
H-8 | high | fixed | e9427073 | Canvas timeout/denial/file-effect guards and probe-only scheduling budget; mutations red/reverted.
H-9 | high | fixed | de7cc2de | Owned runtime killed/reaped after first wait timeout; unrelated process survives; release 6.2.200.
H-10 | high | fixed | a2f26cd6 | MCP probes isolated, partial results rejected and only real protocol denial produces False.

## Log

- 2026-12-06 · Review-r1's 2 blocks, 6 important and 1 minor are applied; spec approved autonomously under ADR-0078.
- 2026-12-13 · Dev1 delivery 1: **partial** — T1 committed as `e90287de`; 47 Windows tests and 37 real-Linux tests passed with zero skips. Clean post-commit level-1/extended receipts, remaining D2/D4/D6 checks and final HANDOFF evidence remain for delivery 2. The tasks census path was corrected to `tests/multiagentg/test_version_unica.py` after the developer's 32-test receipt.
- 2026-12-13 · Dev1 delivery 2: **partial** — all clean-HEAD Windows level-1/extended receipts and D2/D4/D6 completed on `87906e94`; real Linux reported **3 failed, 34 passed** in the conversation-policy cases recorded as SP-2. No push, PR or full local suite.
- 2026-12-13 · Dev1 delivery 3: **completed** — SP-2 root-caused to CRLF stdin path corruption, not product policy. Direct WSL argv gave focused 3 passed and real-Linux **37 passed, zero skipped** on clean HEAD `975c0733`; Windows receipts were **47 + 22 + 32 passed**, with Ruff, ty, capas and all required extended/D1–D9 proofs green. No repository edit or new commit was needed.
- 2026-12-13 · Round 1 · CI run 49150649038 (MultiAgentG) on a9e51172: green
- 2026-12-13 · Round 1 · audit 1 covers r1 in MultiAgentG.
- 2026-12-13 · Round 1 · audit 1 (moonshotai/kimi-k3.1-pro, r1): 4 findings; audit-1.md
- 2026-12-14 · Dev1 delivery 4: **partial** — Round 1 fixes committed as `cc248bff` with release 6.2.199. H-2/H-3 local work, all mutations, Windows/static/generated-file/drift proofs completed: 24 + 47 + 26 + 32 + 7 passed and real JUnit tests=24 failures=0 errors=0 skipped=0. Only final Linux acceptance remained.
- 2026-12-14 · Dev1 delivery 5: **completed** — direct-argv Linux on clean `cc248bff` returned **37 passed, zero skipped, exit 0 in 91.65s**; no new commit or diff. H-4 is recorded in HANDOFF. H-1/H-2 await exact round-2 CI.
- 2026-12-14 · Round 2 · CI run 49194842709 (MultiAgentG) on 69e8cdef: **red**. Six gates passed; pytest reported **1 failed, 8180 passed in 885.14s**. `test_la_conversacion_se_puede_continuar_donde_se_quedo` expected `running` and observed `AGOTADO:waiting_for_confirmation`. The publish step preserved `JUnit aggregate: tests=8181 failures=1 errors=0 skipped=0` and the failure annotation.
- 2026-12-14 · Round 2 · audit 2 covers r1 in MultiAgentG.
- 2026-12-14 · Round 2 · audit 2 (moonshotai/kimi-k3.1-pro, r1): 3 findings; audit-2.md. Official completeness check passed 6/6 rows. H-1–H-4 closed; H-5 red restored-session CI, H-6 final HANDOFF receipt and H-7 two missing JUnit mutation branches remain for one round-2 fixes delivery before round 3.
- 2026-12-14 · Dev1 delivery 6: **completed** — Round 2 fixes: H-5 `ca46d467` and H-7 `01a2c357`, both test-only. Final HEAD receipts: 20 touched + 53 affected + 32 census passed, real JUnit tests=20 failures=0 errors=0 skipped=0, direct-argv Linux 37 passed/zero skipped, Ruff/ty/capas/lock/audit/Cargo/AST green. H-5/H-7 mutations failed and reverted; orchestrator spot check 2 passed in 0.30s. H-6 awaits qualifying round-3 CI. Full report: `%TEMP%\opencode\spec019-dev1-delivery6-report.md`.
- 2026-12-14 · Round 3 · CI run 49369399791 (MultiAgentG PR #138, chain child 1) on 4febec16: **red**. Six gates passed; pytest reported **5 failed, 8164 passed, 4 errors in 1927.16s**. H-8 covers four Canvas probe timeouts/missing files, H-9 four live-Popen CodeMode failures and H-10 the missing ACP `mcp_admitido=False`. No automatic-review workflow exists in this repo (only CI and loop-post-pr); PR reviews/comments are empty, so no review result is pending or claimed.
- 2026-12-15 · Dev1 delivery 7: **completed** — H-8 `e9427073`, H-9 `de7cc2de`, H-10 `a2f26cd6`. Final clean HEAD `a2f26cd6462a295d0912f1762a20f2f72a06030e`: 47 touched + 63 affected + 9 importer + 32 census + 47 Linux passed, JUnit tests=47 failures=0 errors=0 skipped=0, Ruff/ty/capas/lock/Cargo/audit/suppressions/AST/assertion checks green. Release 6.2.200 synchronized; every finding mutation failed and reverted. Orchestrator spot check 3 passed in 18.24s, JUnit 3/0/0/0.
- 2026-12-15 · ADR-0084 source application `16a2093e`: owner selected the PR-linked final R6 receipt. HANDOFF will link the tracker before final CI; no self-referential SHA/run/totals or post-green documentation commit.
- 2026-12-15 · PR0 #139 merged into tracker as `29a2478c` after exact-head run 49489382782 passed all seven jobs on `276558e7`, with empty reviews/comments and same-SHA capas. PR1a #140 merged as `24240dbc` after exact-head run 49494804596 passed all seven jobs on `a2cc72a0`, with empty reviews/comments and same-SHA capas.
- 2026-12-15 · PR1b round-4 candidate `9e7ed825`: exact remaining diff 244 insertions + 55 deletions (299 lines) after merging PR0/PR1a. Independent H-8–H-10 spot check 3 passed in 48.47s with XML totals 3/0/0/0; census 32 passed, Ruff/ty/capas/lock green. Push remains subject to runner/queue preflight.
- 2026-12-15 · Round 4 · CI run 49505370781 on exact `9e7ed825`: Ban-suppressions/canvas/ruff-check green; ruff-format/pytest/dependencias/ty remain queued. Two read-only checks show the only runner `mag-ci-HOSTNAME` offline/busy=false, with four unreadable listener paths. Existing P-107 owner action applies; no cancellation/retry/listener kill and no test failure is claimed. PR2 local `4e791a23` has exact 217 lines and release 6.2.201; it remains unpublished.
