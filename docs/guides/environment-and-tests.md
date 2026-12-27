# Environment and tests: what runs where

The project is **Python 3.14** (`pyproject.toml`, `.python-version`, `ruff.target-version`
and `doctor.MIN_PYTHON` say so, and `tests/multiagentg/test_doctor.py` checks it).
The tests and the gates run in two places that do not see the same thing:

| | CI (GitHub-hosted runners) | Workstation |
|---|---|---|
| OS | Windows x64 | Windows x64 |
| Python | 3.14, installed by `uv` with `.python-version` | 3.14 with `uv` |
| Dependencies | `uv run --locked` (full lock) | `uv sync` |
| Gates | suppressions, `ruff format --check`, `ruff check`, `ty check --python-platform linux`, `pytest`, `canvas` (Node 24.14.1) | the same |

## The seven gates

```bash
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'   # no output
ruff format --check .
ruff check .
ty check --python-platform linux
RUFF=<venv>/Scripts/ruff.exe PYTHONPATH=src python -m pytest tests/multiagentg tests/scripts \
    -o addopts="" -q --noconftest -p no:cacheprovider
mag capas --check      # R1..R6, not a CI gate but always checked
cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run   # `canvas` gate, Node 24.14.1
cd desktop-tauri && npm ci && npm run typecheck && npx vitest run && cargo +1.98.1 test --locked   # `canvas` gate too
uv run --locked python scripts/auditar_dependencias.py   # `dependencias` gate (pip-audit and npm audit)
```

- **Suppressions.** `# type: ignore`, `# ty: ignore` and
  `from __future__ import annotations` are forbidden. The rule applies to every `.py`
  of the repo except `vendor/` (third-party code versioned as it is). The
  banned literals go neither in comments nor in strings: `ty` reads the
  suppression ones and the formatter glues split strings back together.
- **`ty` and the platform.** It is measured with `--python-platform linux`, which is the
  product's platform. The native Windows check flagged 5 POSIX `fcntl` uses
  in `tests/multiagentg/test_doctor.py`; since 2026-09-30 those tests no longer
  import `fcntl` (the other instance is a separate process), not yet measured on
  Windows.
- **`ruff`.** To accuse a file of being badly formatted, use the
  version that `uv.lock` pins; with another one the result is not comparable.
- **JUnit aggregate.** After the pytest matrix run, the workflow always reads
  `test-results/pytest.xml` with `scripts/pytest_annotations.py`. The log prints
  the exact aggregate `tests`, `failures`, `errors` and `skipped` attributes on
  both successful and failed runs, followed by any existing failure annotations.
  The reader returns success for test failures so it does not replace pytest's
  original result; a missing, malformed or aggregate-less XML is an error.
- **Lock.** `pyproject.toml` and `uv.lock` are two files: changing dependencies
  without regenerating the lock makes `uv run --locked` fail. Regenerating it needs a real Python
  3.14. `uv lock --check` checks it without touching the environment.

## What is skipped and why

In a complete environment the project's own suite gives **0 skipped** (measured on 2026-09-30 on
Linux: 1140 passed), the same with the pytest command of the seven gates in `CLAUDE.md` as with `pytest` and
the configuration of `pyproject.toml`. It is the norm: a platform-dependent
test is written for both, and one that needs the vendored server runs
in a separate process with `vendor/` on the path (see trap 18 below).

The only skips left are guards for a tool that is not on
`PATH`; if they appear, the tool is missing from the environment:

- Without `RUFF` (or `ruff` on `PATH`), the tests that pass a cut through the
  formatter.
- Without `sh` (Git for Windows), the tests of `scripts/ci.sh`.
- Without `pwsh` (PowerShell 7), the tests of the `.ps1` files and the one of the
  PowerShell cache. On Linux it is installed from Microsoft's apt repository.
- Without `git`, the one of the post-PR round's diff.
- Without permission to create symlinks on Windows nothing is skipped: the test uses a
  junction.

Outside Windows, tmux is a required test prerequisite. On Debian/Ubuntu, install it with
`sudo apt-get update` followed by `sudo apt-get install -y tmux`; on other distributions, install
the equivalent tmux package. Verify it with `command -v tmux` and `tmux -V` before running pytest.
A missing or unusable tmux is an actionable test failure, never a skipped test.

## Things that confuse

- **`tests/__init__.py` is structural.** Without it, pytest resolves
  `tests/multiagentg` as a top-level package `multiagentg` that shadows
  `src/multiagentg` (collection errors). It is not deleted.
- **The CLI tests run the module** (`test_cli.py` runs
  `python -m multiagentg.presentation.cli` and requires non-empty output).
- **Repo map grammars.** `tree-sitter-language-pack==0.13.0` is pinned
  because it carries the grammars inside the wheel; from 1.x on it downloads them at
  runtime, and the map has to work without a network. The snippets that verify the
  tag queries are in `tests/multiagentg/test_contract_tag_queries.py`.
- **A job with 0 steps that fails within seconds** is not a workflow failure: it is a
  job GitHub did not start (billing, P-012). It is checked in the
  check-run annotations
  (`gh api repos/<o>/<r>/check-runs/<id>/annotations`); the Actions logs
  hang from a bucket that sometimes cannot be read, and the only thing visible through the
  API is the annotations. That is why `ty` runs with `--output-format github`: each
  diagnostic comes out as an annotation with its file and line.
- **A grey step or an `|| true` are not "nothing to see here"**: they are a
  place where a failure hides.

## Do not blame a new failure on a historical measurement

The numbers in these documents are measurements of their date. A new failure
is diagnosed from scratch: reproduce, measure and compare before citing an old
figure.

## Environment traps

1. **Python 3.14 is mandatory** (`requires-python = ">=3.14.0"`); `uv` ≥ 0.12.13.
2. **`from __future__ import annotations` is FORBIDDEN**, like `# type: ignore`
   and `# ty: ignore`: the suppressions gate bans it (over every `.py` of the
   repo except `vendor/`). The banned literals go neither in comments nor in
   strings — `ty` reads the suppression ones, RUF100 forbids an inert noqa and
   `ruff format` glues split strings back together. Express the rule without
   naming the whole literal (for example by building it from parts, as in
   `scripts/verify.py`).
3. **`tests/__init__.py` is LOAD-BEARING**: without it, pytest resolves
   `tests/multiagentg` as a top-level package `multiagentg` that shadows
   `src/multiagentg` (collection errors). Never delete it.
4. **How to run the suites** (detail in the gates section at the top of this
   guide):
   `RUFF=<venv>\Scripts\ruff.exe PYTHONPATH=src python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider`.
   Without `ruff`, `sh` and `pwsh` in the environment, environmental skips
   appear; `msvcrt` always skips on Windows by design.
5. **Touch `pyproject.toml` only knowing what happens to the lock**: changing
   dependencies without regenerating `uv.lock` breaks `uv run --locked`.
   `uv lock --check` checks it without touching the environment.
6. **What is neither committed nor pushed can be lost.** If `push` says
   non-fast-forward, do not force: fetch `origin/<branch>`, reposition and
   re-commit.
7. **One heredoc per command**: `git commit -F -` chained with `&&` swallow
   the next command as the message. One command per call. And `git commit -m`
   does not interpret escapes: direct UTF-8 or `-F -`.
8. **Actions minutes exhausted = jobs with 0 steps in 3-7 s** (P-012): it looks
   like a workflow bug and it is not. Before "fixing" CI: read the ANNOTATIONS
   of the check-run (`gh api repos/<o>/<r>/check-runs/<id>/annotations`) and
   compare the history of the same code. While the repository is private the
   hosted runners spend the plan's quota.
9. **The CLI tests run the module** (`test_cli.py` runs `python -m
   multiagentg.presentation.cli` and requires non-empty output).
10. **tree-sitter grammars pin = `tree-sitter-language-pack==0.13.0`**: it
    ships the grammars inside the wheel (no network); 1.x downloads them at
    runtime and the repo map has to work without network.
11. **The vendor carries own patches on disk and twelve runtime
    hooks**; if the vendor is updated, all of it has to be reapplied.
    Patches (each with a test that fails if it is lost, and all listed in
    `PARCHEADOS` of `tests/multiagentg/test_vendor_manifiesto.py`, which
    requires the rest of the tree to match `vendor/openhands/MANIFEST.sha256`):
    `sdk/utils/command.py` (the `MAG_` prefix does not reach the agent's bash),
    `sdk/llm/utils/telemetry.py` (defensive read of `cache_creation_tokens`),
    `sdk/git/cached_repo.py` and `agent_server/skills_service.py` (no remote
    skill downloads: `REMOTE_FETCH_ENABLED = False`, P-039),
    `agent_server/tool_router.py`, `conversation_router.py` and
    `sub_agents_router.py` (no agent browser, P-028),
    `agent_server/event_service.py` (closing the server interrupts the turn that
    is running instead of waiting for its command). Hooks from `src/` (the
    execution gate of P-021/P-040 and the tolerance of P-051):
    `BashEventService.start_bash_command`, `Agent._requires_user_confirmation`,
    `ConversationService.start_conversation` and `start_acp_conversation`
    (`gate_ejecucion.py`; detected by `test_vendor_confirmacion.py` and
    `test_vendor_conversacion.py`); `mcp_router._probe_mcp_server`,
    `mcp.utils._prepare_mcp_config`, `HookExecutor.execute` and
    `skills.execute._execute_inline_command` (`gate_superficies.py`;
    `test_gate_superficies.py`, `test_vendor_superficies.py`); and
    `resolve_tool` of `sdk/agent/base.py` (`herramientas.py`;
    `test_vendor_herramientas.py`); and the vendor's `git`, P-077:
    `_run_git_subprocess` of `sdk/git/utils.py` and the `subprocess` module of
    `agent_server/file_router.py` and of `sdk/skills/utils.py`
    (`git_seguro.instalar_git_sin_config_ejecutable`; `test_vendor_git.py`
    fails with every new vendor `git` that does not go through there). Our own
    wiring also pins the vendor's global config (`_fijar_config_vendor`,
    P-027; conversations, bash events and worktrees under `--data-dir`),
    shields its session keys (`guardia.py`, P-020) and turns off tool
    preloading and the VS Code server (P-052). The canvas carries the visible
    brand texts changed to "MultiAgentG" and, added on 2026-09-30,
    `vitest.setup.ts`, `__mocks__/zustand.ts`, `test-utils.tsx`, the
    `typecheck` script, its original lock and the `.gitignore` exception; the
    agent's UI tool no longer offers the `vscode` tab.
12. **Nothing in the repo says that something is a copy of another project**:
    `scripts/gate_origenes.py` checks it (and the test `test_gate_origenes.py`).
    Only third-party copyright and license notices may name their origin.
    The reports in `docs/audits/` comply: they say "vendored agent server" and
    "reference product".
13. **The git guard of the owner's workstation (`guardia_git`) asks for a click
    of theirs to merge PRs with non-green checks.** It is neither bypassed nor
    is the command repeated: ask the owner in the chat and wait.
14. **Never read or print `.env` or `MultiAgentG.gitcredentials`** (the second
    holds a personal token the owner must rotate). Neither is tracked.
15. **Working from the cloud (Linux)**: there is no `msvcrt`, Tauri, Inno Setup
    or Ollama. The good `uv` is in `/usr/local/bin/uv` (the one in
    `~/.local/bin` is 0.8.17 and fails on `required-version`):
    `export PATH=/usr/local/bin:$PATH`. PowerShell 7 is installed from
    Microsoft's apt repository (`packages.microsoft.com`, allowed; GitHub
    releases are not): without it, the `ci.ps1` tests of `test_ci_scripts.py` and the
    PowerShell cache one skip. With the vendor already importable,
    `scripts/verify.py --rapido` gives 15 OK and 0 FAIL. Use
    `ty --python-platform linux`. Do not work on `main`.
16. **The cloud network denies `download.pytorch.org`**, which `uv lock` needs
    for the `voice_local` extra. P-017 was solved without that extra in a copy
    and transplanting only the new packages into the lock; `uv lock --check`
    validates it without network. To regenerate the whole lock: allow that
    domain in the cloud environment or do it on the owner's workstation.
17. **Environment variables are case-sensitive on Linux**: PowerShell reads
    `PSModuleAnalysisCachePath` as is; in upper case it works on Windows and is
    ignored on Linux (that is how `test_powershell_cache.py` was broken without
    anyone seeing it).
18. **0 skipped is the norm**: a platform-dependent test is written for both
    (e.g. the "other instance" is a real process,
    `tests/multiagentg/otra_instancia.py`, because msvcrt sees no contention
    between descriptors of the same process) and a test that needs the vendor
    runs in a separate process with `vendor/` on the path (the suite does not
    put it there; pattern: `test_vendor_estado.py`). The existing guards for
    `git`, `sh` and `pwsh` remain. Outside Windows, tmux is required: install
    and verify it before the suite; a missing tmux fails with its installation
    reason and never skips a test.
19. **Real litellm under `filterwarnings = error`**: the first response it
    builds in a process emits a pydantic `UserWarning` that litellm turns into
    `APIConnectionError`. Tests that use real litellm import
    `tests/multiagentg/servidor_falso.py` (it warms litellm up on import) or
    scope the warning with `@pytest.mark.filterwarnings`.
20. **Canvas**: for tests use `npx vitest run` (`npm test` goes through
    `make-i18n` first). `npm install` from scratch with npm 10.9.7 aborts
    (`edgesOut`); with the versioned lock `npm ci` is enough. The lock is no
    longer the original: since 2026-10-01 it carries the upgrades that closed
    its vulnerabilities (P-101) and it is in the manifest's list of modified
    files; the CI's `npm audit` watches that they do not come back. A new file
    under `vendor/agent-canvas` makes `test_vendor_manifiesto.py` fail until it
    is declared in `CANVAS_PROPIOS` (and a manifest file that is modified, in
    the list of modified files). Node 24.14.1 for Linux is downloaded from
    nodejs.org checking its sha256 against `SHASUMS256.txt`.
21. **`mag bench` does not run model code without `--ejecutar-codigo`**: the
    isolated executor is not a sandbox (P-079) and running it by default needs
    the owner's explicit approval.
22. **No local service may hold `127.0.0.1:11434` while the suite runs**: the
    installer tests bind their fake Ollama there. On Windows a socket bound
    without `SO_REUSEADDR` takes the port exclusively, so the test's
    `SO_REUSEADDR` bind fails with `WSAEACCES` (WinError 10013), never with
    "address in use" — which is why it reads as a permissions error and not as
    a port conflict. Measured twice (2026-12-02 and 2026-12-03) with a local
    Ollama left serving. Stop it before running the suite locally: `ollama` is
    only needed by the P-110/P-103 probes.
23. **A loaded machine turns the subprocess tests red** (P-102): while heavy
    searches and a large download ran on the same machine, the pytest job went
    from its 648 s baseline to 1816 s and five tests that start a server in a
    subprocess (`test_vendor_compactacion.py` once, `test_vendor_bandeja.py`
    four) ended in `subprocess.TimeoutExpired` at setup. Run the suite on an
    idle machine: the timing tests are the first thing that breaks, and their
    red is not a code failure.
24. **A tool never waits for the state of its conversation.** The server runs a
    turn with `arun()`: its loop holds the state lock for the whole step and the
    tools run in other threads, so a tool, or a hook around it, that takes
    `with conversation.state` waits for itself, and so does one that waits for a
    lock whose holder waits for the state. The synchronous `run()` hides it: the
    tool runs there in the thread that holds the lock. What touches the state
    from a tool is tested through the real server (`servidor_real.py`: `mag
    server` in a process of its own with only the brain scripted, and the stacks
    of the server in the failure). The rule the undo history follows is written
    under "Locks" in `historial_agente.py`.

## The model ladder is a hypothesis, not a measurement

`docs/ladder.example.toml` and `application/ladder` are the design; the ratios
they produce are not measured against real benchmarks. Treat them as
configuration, not as truth. Since 2026-09-30 `mag bench` measures for real
(30 deterministic tasks over HTTP) and `mag health` probes the profiles of
`brains.toml`, but the bench result does not feed the ladder yet (P-065) and
the band thresholds are still not calibrated against real models.
