# Spec 007 · CI hardening

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 9; needs the owner's approval before work)
- **Topic:** the CI gives the same verdict on a loaded self-hosted runner and whatever the PATH holds, audits every dependency lock, and `main` only takes merges with green gates.
- **Ticket:** —
- **Decisions:** ADR-0014, [ADR-0026](../../adr/0026-zero-skipped-tests.md), ADR-0047, [ADR-0054](../../adr/0054-no-dependabot-ci-audits-dependencies.md); creates none
- **Design:** none
- **Depends on:** —

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-102 (time limits on a loaded runner), P-104 (two vendor probes that error depending on the workstation), P-035 (unbounded and unaudited dependencies), P-098 (the rebuilt runner's full green run), P-010 (`main` unprotected) | `tasks-r1.md` | not opened |

## Why

- **Time limits break on a loaded runner (P-102).** In the CI run relaunched after rebuilding the runner with `instalar-runner.ps1` (`36833939464`, attempt 2), the `pytest` job failed while the same machine was building the canvas, running vitest and opening browsers; the previous run of the same SHA had passed. Job log `111651399685`: `test_litellm_transport.py::test_timeout_real_corta_la_espera_y_es_fallo_timeout` with `assert 34.90 < 20`; `test_ejecutor_python.py::test_un_bucle_que_imprime_sin_parar_se_corta_por_tope_de_salida` with `assert (…) < 15` (20.9 s); `test_bench_ejecucion.py` (two tests) and about ten `git worktree add` exhausting 120 s at once. The machine also runs the `claude`, `web`, `bot` and `app` runners, so outside load is normal, not exceptional. Already done (`b4cb1a7e`): the time bounds use the named margins of `tests/multiagentg/plazos.py` and `test_cotas_de_tiempo.py` fails if a bare number comes back. Left: the verification under load and the `concurrency` decision.
- **Two vendor probes error depending on the workstation (P-104).** Both are module fixtures, so a failing probe errors every test of its file. `tests/multiagentg/test_vendor_superficies.py` (16 tests) launches `sh -c` and gives 16 errors with `FileNotFoundError: [WinError 2]` when the workstation's `PATH` brings only `C:\Program Files\Git\cmd` (no `sh.exe`); with `C:\Program Files\Git\usr\bin` or `\bin` in front it passes 16 of 16. The CI runner meets it (`docs/guides/runner.md:37-38`, `scripts/instalar-runner.ps1` prepends Git's `bin`), but the test neither checks nor says it. `tests/multiagentg/test_vendor_conversacion.py` (16 tests) gives 16 errors with `RuntimeError: PowerShell is not available on this system` (`vendor/openhands/tools/terminal/terminal/factory.py:74`) when the machine is loaded and passes idle on the same `PATH`: it does not depend on `sh`; the vendor waits only 5 s for each PowerShell candidate (`factory.py:32-55`), the same kind of failure as P-102.
- **Unbounded and unaudited dependencies (P-035).** `pyproject.toml` declares almost everything as `>=` ranges with no upper bound; the Rust lock of the desktop app (`desktop-tauri/Cargo.lock`) has been audited by nothing since Dependabot left (no `cargo audit` in CI); there is no dependency-review, CodeQL nor gitleaks. Already done: the 12 unused declared dependencies were removed (`tests/scripts/test_dependencias_usadas.py` keeps them out) and the `dependencias` job audits the Python and canvas locks on every pull request (`pip-audit` and `npm audit`).
- **The rebuilt runner has no full green run (P-098).** `scripts/instalar-runner.ps1` was run for real on 2026-10-05 on the owner's machine (removal, fresh registration and repeated registration, two real failures fixed with their tests). Runner `mag-ci-HOSTNAME` (id 22) is `online` from `D:\ci\runners\mag`; `Get-ScheduledTask mag-runner` shows `DisallowStartIfOnBatteries=False StopIfGoingOnBatteries=False RestartCount=999`; `D:\ci\runners\mag.antes`, the folder of the previous setup, is not deleted. The test run (`36833939464`, attempt 2) failed in `pytest` by load (P-102) and was cancelled.
- **`main` is unprotected (P-010).** `gh pr view 8 --json statusCheckRollup,mergeCommit,state` shows pull request #8 `MERGED` at `c2808bb` with `pytest` and `validate (ubuntu-latest)` in `FAILURE`. `gh api repos/gdesousa-dev/MultiAgentG/branches/main` returns `"protected": false`, and `gh api repos/gdesousa-dev/MultiAgentG/rules/branches/main` returns 403 `Upgrade to GitHub Pro or make this repository public to enable this feature`: a private repo on the Free plan has neither rulesets nor branch protection. The repo's mitigation (CI after each push to `main`, validation on the current SHA, merge tied to that SHA) does not replace server-side protection.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-102: the suite passes on the runner under outside load, with the heavy jobs run one at a time (`concurrency` in `.github/workflows/tests.yml`) or not, as the owner decides at step 3. | the suite passes three times in a row with a Rust build running at the same time; the commit cites P-102. |
| R2 | r1 | P-104: `tests/multiagentg/test_vendor_superficies.py` reports no error without Git's `usr\bin` on `PATH`, or fails with a message that names the missing `sh` instead of `WinError 2`; `tests/multiagentg/test_vendor_conversacion.py` does not error with "PowerShell is not available on this system" when the machine is loaded. | `test_vendor_superficies.py` run with and without Git's `usr\bin` on `PATH` (no error, or the named requirement); `test_vendor_conversacion.py` passes three times in a row under the load of P-102's check; the commit cites P-104. |
| R3 | r1 | P-035: the major versions in `pyproject.toml` have an upper bound, and the `dependencias` job also audits `desktop-tauri/Cargo.lock`, with `cargo audit` once the runner has Rust or with an audit of `Cargo.lock` against the RustSec database without compiling, as the owner decides at step 3. | `uv lock --check` clean, the suite green and the `dependencias` job covering `Cargo.lock`; the commit cites P-035. |
| R4 | r1 | P-098: a CI run passes complete on the rebuilt runner (the CI of the phase's pull request counts); after it, the entry is deleted and, with the owner's approval, so is `D:\ci\runners\mag.antes`. | `online` in `gh api repos/gdesousa-dev/MultiAgentG/actions/runners` and a full green CI run (seven gates) on a SHA of the branch. |
| R5 | r1 | P-010: as the owner decides at step 3 (make the repo public or move it to the Pro plan), `main` has a rule that requires the CI gates (the entry lists `Ban suppressions`, `ruff-format`, `ruff-check`, `ty`, `pytest`, `playwright`, from the retired `AGENTS.md` §2), and the owner reviews who can bypass it. | `gh api repos/gdesousa-dev/MultiAgentG/branches/main` shows `"protected": true` and GitHub blocks a smoke pull request with any of those gates pending or failed. |

## Out of scope

- dependency-review, CodeQL and gitleaks, which P-035's evidence names and its plan does not.
- How the runner is mounted (ADR-0047) and moving CI to hosted runners (ADR-0014).
- Repository settings other than `main`'s protection (approval for external contributors, a dedicated runner user) and the token rotation: owner actions of spec 006's step 3.

## Final validation

Pending.
