# Design · Spec 019 · Zero-skip compliance

- **Patterns:** none; the change refactors test fixtures and makes existing CI prerequisites explicit.

## The problem

The current fixture cross-product executes every scenario for every test and uses skips to select one. The Canvas hash assertion is correct but its package is not provisioned in the pytest job. Two additional vendored modules also skip without tmux. The fix must preserve coverage and make the environment satisfy every test.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Headless tests | `tests/multiagentg/test_headless_run.py` | Keep one execution helper; expose three module-scoped scenario fixtures and remove scenario/tmux skips. |
| Vendored-terminal tests | `tests/multiagentg/test_headless_run.py`, `tests/multiagentg/test_vendor_conversacion.py`, `tests/multiagentg/test_vendor_sesion_restaurada.py` | Keep the shared helper and scenario fixtures; replace every non-Windows tmux skip with an actionable pre-subprocess prerequisite failure, leaving every existing assertion unchanged. |
| Canvas hash test | `tests/multiagentg/test_vendor_canvas_skills.py` | Remove the missing-package skip and assert the package prerequisite explicitly. |
| CI | `.github/workflows/tests.yml` | Add exactly two pytest-only steps: pinned Node, then locked Canvas dependencies before Run. |
| Workflow tests | `tests/scripts/test_workflow_canvas.py` | Parse tests.yml and assert both conditions, action/Node pins, working directory and order before Run; assert the existing Canvas job retains its current steps. |
| Linux prerequisites | `docs/guides/environment-and-tests.md`, `CLAUDE.md` | Replace every tmux-specific statement that permits a missing-tool skip with required-tool installation and verification instructions; leave unrelated tool guards unchanged. |
| Release | Eight existing version-bearing files | Choose next free patch above `origin/main` and every open branch/PR; synchronize all sources, regenerate `uv.lock` and preserve installer BOM. |
| Evidence | `HANDOFF.md` and the integration tracker PR | HANDOFF links the tracker PR; its exact-head checks publish CI/JUnit evidence and its same-SHA capas receipt completes R6. HANDOFF retains the real-Linux prerequisite command/summary. |

The helper receives a scenario name and a `tmp_path_factory`, preserving the existing environment, subprocess probe, timeout and result parsing. `salida_finish`, `salida_blocked` and `salida_sin_prompt` each call it once at module scope. Each former test keeps its assertion body but receives only its matching fixture.

The quality matrix adds exactly two steps, both `if: matrix.id == 'pytest'`, after Install Python and before Run: (1) Install Node using `actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020` with `node-version: "24.14.1"`; and (2) Install Canvas dependencies with `working-directory: vendor/agent-canvas` and `run: npm ci`. Neither runs for ruff-format/ruff-check/ty. The existing Canvas job remains unchanged and no artifacts pass between jobs.

The Linux prerequisite is verified before the headless subprocess starts. A missing `tmux` raises `AssertionError` containing `tmux` and `Debian/Ubuntu: sudo apt-get install tmux`; a focused regression replaces `subprocess.run` with a fail-if-called fake and permits no skip exception. Real-Linux acceptance runs `command -v tmux`, `tmux -V`, then:

`uv run --locked python -m pytest tests/multiagentg/test_headless_run.py tests/multiagentg/test_vendor_conversacion.py tests/multiagentg/test_vendor_sesion_restaurada.py -o addopts="" -q --noconftest -p no:cacheprovider`

Record the Linux environment, exact command, exit status and summary in `HANDOFF.md`. Windows CI alone is not evidence for R2.

## Design decisions

- Preserve all three expensive scenario runs and every original assertion; only skip-only parameter combinations disappear.
- Documentation wording is: “Outside Windows, tmux is a required test prerequisite. On Debian/Ubuntu, install it with `sudo apt-get update` followed by `sudo apt-get install -y tmux`; on other distributions, install the equivalent tmux package. Verify it with `command -v tmux` and `tmux -V` before running pytest. A missing or unusable tmux is an actionable test failure, never a skipped test.”
- `CLAUDE.md` says: “The environment brings `ruff`, `git`, `sh`, and `pwsh`, or their existing tool-guarded tests skip. Outside Windows, tmux is required: install and verify it before the suite; a missing tmux fails with its installation reason and never skips a test.”
- Final acceptance uses generated `test-results/pytest.xml` aggregate skipped count 0, not console formatting. Under ADR-0084, HANDOFF links the stable integration tracker PR; its exact-head checks identify the final SHA/run and preserve the verbatim console summary and JUnit tests/failures/errors/skipped totals. The same-SHA `mag capas --check` command/result is recorded in that PR. HANDOFF states the evidence location and acceptance rule before the run, never an unobserved result, and no post-green documentation commit is needed.
