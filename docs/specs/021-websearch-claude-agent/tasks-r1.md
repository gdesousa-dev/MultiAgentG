# Tasks r1 · Spec 021 · Claude Agent websearch provider

- **Status:** T1–T3 and T5–T11 done; audits pending
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; registry, process adapter and normalization share the same provider contract
- **Branch:** `feat/021-agent-websearch`, base the local `migration/public`, which already has specs 015 and 020; worktree `.claude/worktrees/agent-websearch`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Add the closed process transport, explicit registry selection, `ProviderAnswer` pipeline and hosted summary-first payload while preserving every direct provider | `src/multiagentg/domain/websearch.py`, `src/multiagentg/infrastructure/web/providers.py`, `src/multiagentg/infrastructure/web/search.py`, `src/multiagentg/infrastructure/agent_server/websearch_body.py`, `tests/multiagentg/test_web_search.py`, `tests/multiagentg/test_websearch_tool.py`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | API contract, Dependencies, Cross-cutting configuration | R1, R7, R8 | test-driven-development, work-unit-commits | done | `887b9490` |
| T2 | Implement executable resolution/version checks, exact restricted WebSearch invocation, per-query cwd, settings/environment isolation, bounded process lifecycle and closed sanitized errors | `src/multiagentg/infrastructure/web/claude_agent.py`, `tests/multiagentg/test_web_claude_agent.py`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, Dependencies, Cross-cutting configuration | R2, R3, R4, R5 | test-driven-development, systematic-debugging, work-unit-commits | done | `4941cc54` |
| T3 | Complete structured-output normalization, integrate adapter/pipeline behavior, document prerequisites and synchronize all eight release surfaces | `src/multiagentg/infrastructure/web/claude_agent.py`, `src/multiagentg/infrastructure/web/search.py`, `tests/multiagentg/test_web_claude_agent.py`, `tests/multiagentg/test_web_search.py`, `tests/multiagentg/test_websearch_tool.py`, `docs/guides/web-search.md`, `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | API contract, Dependencies, Cross-cutting configuration | R6, R9 and final R1–R8 integration | test-driven-development, work-unit-commits | done | `a6a60eb0` |
| T4 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | pending | — |
| T5 | An unknown option is an incompatible Claude Code whatever its nonzero exit code (R2 as amended) | `claude_agent.py`, its test, `spec.md`, `design.md`, release surfaces | API contract | R2 | test-driven-development | done | `af7d4e6e` |
| T6 | Only what the user started `mag` with chooses the account of a search (R4 as amended) | `infrastructure/launch_environment.py`, `claude_agent.py`, `presentation/cli.py`, `agent_server/headless.py`, their tests, the guide, `spec.md`, `design.md`, release surfaces | Auth or security | R4, R9 | test-driven-development | done | `d0bb16bd` |
| T7 | A021-01: a query is never run as a command of Claude Code | `claude_agent.py`, the guide, their tests, `spec.md`, `design.md`, release surfaces | Auth or security | R3 | test-driven-development | done | `60c616e4` |
| T8 | A021-02: the list of what `mag` added reaches the agent's terminal | `launch_environment.py`, their tests, `spec.md`, `design.md`, release surfaces | Auth or security | R4 | test-driven-development | done | `e52dcf53` |
| T9 | A021-06: a relative `OPENCODE_CLAUDE_PATH` is refused | `claude_agent.py`, the guide, their tests, `spec.md`, `design.md`, release surfaces | Auth or security | R2 | test-driven-development | done | `dc285819` |
| T10 | A021-03 and A021-04: no descendant escapes, on Windows or Linux | `bounded_process.py`, `linux_supervisor.py`, their tests, `spec.md`, `design.md`, release surfaces | Auth or security | R5 | test-driven-development | done | see the log |
| T11 | A021-07: a batch file in a folder with signs is launched | `bounded_process.py`, their tests, `spec.md`, `design.md`, release surfaces | API contract | R2 | test-driven-development | done | see the log |

Skills for the brief: `test-driven-development`, `systematic-debugging`, `work-unit-commits`.

Order: T1 defines the transport and answer contract; T2 implements the process against it; T3 completes normalization, integration, guide and release. Each task is test first. Because every task changes runtime code, T1, T2 and T3 each increment the patch and synchronize all eight release sources plus `uv.lock` in their own commit; recalculate the next free version across every active branch/PR before each task rather than reusing a prior reservation. Forecast: about 250 + 450 + 250 written lines; T2 exceeds the indicative 400 because process isolation and failure matrices cannot be weakened to fit.

## Exploration

- `spec.md` R1–R9 and `design.md` are approved after all 11 independent findings were applied; `review-r1.md` contains the complete evidence and Applied section.
- `domain/websearch.py:45-60` currently lacks transport/transport validation; `infrastructure/web/search.py:36-83,129-176` currently returns direct lists only.
- `infrastructure/web/providers.py:25-65` currently registers Tavily; other direct providers arrive through prerequisite spec 020.
- `websearch_body.py` and `test_websearch_tool.py` arrive through prerequisite spec 015 and must preserve its direct-provider serialization.
- The canonical process argv, relay prompt, per-query cwd, closed errors, URL grammars and `ProviderAnswer` mapping are fixed in `design.md` and review B-1–M-1.
- `tests/multiagentg/test_version_unica.py` is the valid version census; no `tests/scripts/test_version_unica.py` exists.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_web_claude_agent.py tests/multiagentg/test_web_search.py tests/multiagentg/test_websearch_tool.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: run `rg` on every touched module's import path and run each resulting test file without expanding into the full suite
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/multiagentg/test_version_unica.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
```

Extended level 1, when a task touches a risk zone (its `Zone` cell in the task table):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | `claude_agent.py`, environment/base-URL/process boundaries | Secret-sentinel and unauthorized-credential refusal before process creation, base-URL syntax/destination-order tests, exact environment and settings isolation, process-tree cleanup on both platform emulations |
| API contract | `domain/websearch.py`, `search.py`, `websearch_body.py`, normalized payloads | Direct-provider compatibility snapshots, `ProviderAnswer` field transport, hosted summary-first and `contado`-last serialization, existing websearch suites |
| Dependencies | `pyproject.toml`, `uv.lock` | `uv lock --check`, dependency audit and `pytest --collect-only -q` over touched test files |
| CI workflows and scripts | none in this revision | none |
| Cross-cutting configuration | provider/executable/process configuration and product version | `pytest --collect-only -q`, exact argv/cwd/environment tests on Windows and direct-argv Linux with no skips, version/BOM/Cargo checks |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

No real Claude credential, real provider traffic, full local suite or automatic retry is used. The final CI supplies the full-suite JUnit aggregate and zero-skip receipt.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Explicit registry selection, no fallback/key requirement and unchanged off/gate/limiter/accounting order |
| R2 | Explicit path/PATH resolution, one version probe per executable, minimum version and exact unknown-option signatures |
| R3 | Exact argv/stdin/relay prompt/max-turns, settings sentinels, fresh nonshared cwd and cleanup |
| R4 | Environment allowlist, subscription/default override, forced-off traffic, base-URL grammar before destination policy |
| R5 | Deadline, bounded readers, timeout/tree cleanup, all eight closed errors and zero retries |
| R6 | Structured schema, URL/snippet normalization, both `resumen` fields and invalid-response classes |
| R7 | Hosted summary-first insertion order and direct-provider byte/snapshot compatibility |
| R8 | Both transports, `ProviderAnswer` mapping, direct-list compatibility and no provider-name special case |
| R9 | Guide/dependency/version/lock/BOM checks, fake-only process tests and final CI/JUnit evidence |

## Open problems folded in

None related: P-124 is only the aggregate parity tracker; spec021 does not close it directly. `PROBLEMS.md`, R1–R9 and the review findings were checked when these tasks were written.

## Spec problems

- R2 recognised an unknown option by exit code 2 only. The installed Claude Code 2.1.329, run with an empty configuration folder and no key (no account, no call), writes `error: unknown option` and exits with **1**. Resolved 2026-12-26: R2 and the code accept any nonzero exit with that text (T5).
- `design.md` does not say how a signed-out account is recognised. The same run exits with 1 and answers `is_error: true` with `Not logged in · Please run /login` on the standard output; the adapter reads the documented sign-in phrases there and on the error output, only on a nonzero exit.

## Deviations accepted in the audit

None yet.

## Review ledger

Round 1 of 5

No findings yet. Independent spec-review findings B-1–B-4, I-1–I-6 and M-1 were applied and approved in `review-r1.md`; they are not open implementation findings.

## Log

- 2026-12-14 · Independent review returned 4 blocks, 6 important and 1 minor; every proposal was applied and spec approved autonomously under ADR-0078. Tasks r1 opened; implementation/branch/worktree remain blocked until specs 015 and 020 merge.
- 2026-12-26 · T1 `887b9490`, T2 `4941cc54`, T3 `a6a60eb0`. Outside the listed files, `web/bounded_process.py` and its test hold the process wall, caps and tree end. The program is looked for only in the absolute folders of PATH, because a bare `shutil.which` starts in the current folder on Windows.
- 2026-12-27 · Audit 1 (`audit-021.md`): seven findings, six real. A021-01 `60c616e4`, A021-02 `e52dcf53`, A021-06 `dc285819`; A021-03 and A021-04 in the commit that cites them, and A021-07 in the next one. A021-05 was refuted: the message layer already cuts what reaches the model.
