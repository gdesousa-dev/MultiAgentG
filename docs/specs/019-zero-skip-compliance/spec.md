# Spec 019 · Zero-skip compliance

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-06 (ADR-0078 autonomous approval after applying every review-r1 finding)
- **Topic:** Execute every currently skipped headless and Canvas-hash assertion and make every non-Windows tmux precondition executable without skipping it.
- **Ticket:** ADR-0026 / completion condition 5
- **Decisions:** Uses ADR-0026, ADR-0078 and ADR-0084. Creates no product-feature decision.
- **Design:** `design.md` fixes scenario-specific fixtures and CI dependency provisioning.
- **Depends on:** `fix/sesion-reinicio-pc` merged first so the current headless fixes are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-06 | Seven current skips removed structurally, every tmux skip removed and CI/JUnit proving zero skips | `tasks-r1.md` | open |

## Why

One module-scoped `salida` fixture is parameterized over three headless scenarios. Each of its three consumer tests skips the other two parameter cases, producing six intentional skips on Windows. The Canvas source-hash test also skips when `node_modules/@openhands/extensions` is absent because the pytest job does not install Node dependencies. Two more vendored test modules contain tmux skip guards. ADR-0026 forbids leaving those assertions disabled.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | The headless module replaces the parameterized `salida` fixture with three scenario-specific module fixtures backed by one shared execution helper. `finish`, `blocked` and `sin_prompt` each run exactly once and each test executes only its own complete assertions, with no `pytest.skip` for another scenario. | Test collection shows the same three scenario tests; the three explicit node IDs run and report three passed, zero skipped, with the original assertions intact. |
| R2 | r1 | All three current tmux consumers — `test_headless_run.py`, `test_vendor_conversacion.py` and `test_vendor_sesion_restaurada.py` — treat tmux as a required non-Windows prerequisite. Each fixture fails before starting its subprocess when tmux is unavailable; none may skip or use a vendored fallback as a passing substitute. | An AST guard finds no tmux-related `pytest.skip`, `skipif` or `xfail` in those files. A simulated non-Windows/missing-tmux probe replaces `subprocess.run` with a fail-if-called fake and raises `AssertionError` containing `tmux` and `Debian/Ubuntu: sudo apt-get install tmux`, never a skip exception. Real Linux acceptance runs `command -v tmux`, `tmux -V`, then the three files with the declared pytest command and records environment, exit and summary in HANDOFF.md. |
| R3 | r1 | The quality matrix adds exactly two steps, both `if: matrix.id == 'pytest'`, after Install Python and before Run: Install Node using `actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020` with `node-version: "24.14.1"`; then Install Canvas dependencies with `working-directory: vendor/agent-canvas` and `run: npm ci`. Neither runs for ruff-format/ruff-check/ty. The Canvas job remains unchanged. | `tests/scripts/test_workflow_canvas.py` asserts both conditions, action/Node pins, working directory and order `Install Node` → `Install Canvas dependencies` → `Run`, plus unchanged Canvas steps. The source-hash test executes every comparison without a missing-package skip. |
| R4 | r1 | No assertion, test function or executed scenario is deleted or weakened. Only the six combinations whose sole behavior is to skip are removed. The three original headless functions, their 14 test-body assertions and the shared RESULTADO probe assertion remain unchanged; other affected tmux and Canvas assertions remain intact. An explicit package-prerequisite assertion is permitted; no new skip/xfail replaces a removed one. | `git diff --unified=0` over every affected test file shows that outside fixture construction, selector removal and prerequisite checks, every pre-existing assertion expression remains. Collection and final totals confirm no executed coverage is lost. |
| R5 | r1 | Because `.github/workflows/tests.yml` is a CI script, r1 includes a patch-version bump in the same commit. Choose the next free version above `origin/main` and every open branch/PR, regenerate `uv.lock` and synchronize all eight version sources while preserving the installer BOM. | `uv lock --check`, `tests/multiagentg/test_version_unica.py` and `tests/scripts/test_release_manifest.py` pass; installer bytes retain the UTF-8 BOM. |
| R6 | r1 | The final-head CI pytest job executes with zero skipped tests, and all seven gates plus `mag capas --check` are green on that same SHA. Zero skipped is verified from generated `test-results/pytest.xml` aggregate skipped count, which must be 0; the console summary is published verbatim even when it prints only passed. Under ADR-0084, the integration tracker PR is the durable receipt: its exact-head checks identify the final SHA/run and publish the console summary and JUnit tests/failures/errors/skipped totals, and its same-SHA capas receipt completes acceptance. No earlier-SHA result substitutes for final-head green CI. | HANDOFF.md links the stable tracker PR and identifies its exact-head checks and same-SHA capas receipt as the final R6 evidence, without copying that head's hash/run/totals into the tracked file. HANDOFF.md also retains the Linux command/summary required by R2. No post-green documentation commit is required. |

## Problems this spec closes

None directly: P-124 is parity work, not the zero-skip tracker. ADR-0026, the current skips and every tmux consumer were checked on 2026-12-06; the completion condition itself requires this unit.

## Out of scope

- Rewriting headless behavior, snapshots or Canvas skill generation.
- Deleting legitimate assertions, introducing xfail or treating a missing prerequisite as an environmental pass.
- Real provider traffic, cross-job artifact dependencies or a second Node dependency installation path.

## Final validation

Pending.
