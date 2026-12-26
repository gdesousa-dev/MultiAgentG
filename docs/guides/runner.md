# Own CI runner

Since 2026-12-22 the quality gates (`.github/workflows/tests.yml`) run on
**GitHub-hosted** Windows runners (`windows-latest`), in parallel: the single
self-hosted machine stopped being the bottleneck. The **self-hosted** GitHub
Actions runner described in this guide, on Windows with the labels
`self-hosted, windows, x64, mag-ci`, serves `loop-post-pr` and local work, so those
do not depend on the minutes or the billing state of GitHub's runners (P-012).

## What runs and what does not

| Workflow | Runner | Note |
|---|---|---|
| `CI` (`tests.yml`) | GitHub-hosted (`windows-latest`) | the seven gates: suppressions, `ruff format`, `ruff check`, `ty`, `pytest`, `canvas` and `dependencias` |
| `loop-post-pr` | own | manual only (`workflow_dispatch`) |

The `dependencias` job runs `scripts/auditar_dependencias.py`: `pip-audit`
(pinned version) on the Python lock and `npm audit --omit=dev` on the canvas
lock; it fails if an advisory remains that is not accepted with a reason in
`scripts/auditoria_excepciones.toml`. It queries PyPI and the npm registry, the
same places the packages are already downloaded from. It replaces Dependabot.

The `canvas` job runs `npm ci`, `npm run typecheck` and `npx vitest run` in
`vendor/agent-canvas` with Node 24.14.1 pinned (`actions/setup-node` by SHA, the
same version that `scripts/install-mag.ps1` installs): the runner does not need Node
preinstalled, but it does need network access to download it. No telemetry to third parties
(`NEXT_TELEMETRY_DISABLED`, `DO_NOT_TRACK`, `npm_config_fund`, `npm_config_audit`,
`npm_config_update_notifier`).

The `CI` jobs skip PRs that come from a fork
(`head.repo.full_name == github.repository`), and they run on GitHub-hosted
runners, not as a user of this machine. That `if:` does not protect the
self-hosted runner: a `pull_request` run uses the PR's own workflow file, so a
fork can delete it and set `runs-on` to the runner's labels (see "Trust
boundary" below).

## Installation

1. **Dedicated user.** Create a local user without administrator rights (for example
   `mag-ci`) or use a VM. Do not use the profile where your working tree lives:
   there are `.env` and credentials there that a job's code could read.
2. **Requirements for that user:** `git`, PowerShell 7 (`pwsh`) and `sh` (Git for
   Windows) on `PATH`. Without `sh` and `pwsh`, part of `tests/scripts` is skipped.
   `uv` and Python are installed by the workflow itself (`setup-uv` with the version
   pinned in `CI_UV_VERSION`).
3. **Registration token.** On GitHub: *Settings → Actions → Runners → New
   self-hosted runner*. It expires after an hour and works once. It is a credential:
   do not paste it into files or on the command line.
4. **Registration.** With that user:

   ```powershell
   $env:MAG_RUNNER_TOKEN = "<registration token>"
   .\scripts\instalar-runner.ps1
   ```

   The script downloads the pinned version of the runner, **verifies its sha256 before
   extracting it** and registers it with the `mag-ci` label. Without administrator rights it leaves a
   scheduled task `mag-runner` that starts at logon
   (`Start-ScheduledTask mag-runner` to start it now). With `-Servicio` it
   installs it as a Windows service (it needs an elevated console); with `-Efimero`
   the runner unregisters after one job.
   The script also writes `POWERSHELL_TELEMETRY_OPTOUT=1` into the `.env` file
   of the runner folder (without touching the other lines, e.g. the proxy ones):
   PowerShell 7 sends telemetry unless that variable is 1, and the repo
   carries no telemetry to third parties (P-074). The runner reads `.env` at start and every
   job inherits its variables, so it has to be restarted (the `mag-runner` task or
   the service) if it was already running when the script is run again. Both
   workflows repeat it in their `env:`, so a runner installed by hand
   without that `.env` does not send it during a job either.
5. **Repo settings** (owner only): *Settings → Actions → General → Fork
   pull request workflows*: **Require approval for all external contributors**, and
   protection of `main` requiring the checks of `tests.yml`.

## Current installation (owner's workstation, 2026-10-01)

**Owner's decision (2026-10-01):** the runner runs with the owner's user,
mounted like the other runners of that machine, instead of the
dedicated user of step 1. The dedicated user stays as the stricter alternative.

- **Where:** `D:\ci\runners\mag`, runner `mag-ci-HOSTNAME`, labels
  `self-hosted, Windows, X64, mag-ci`, version 2.337.0 extracted from the ZIP already
  downloaded in `D:\ci\descargas` after checking the same sha256 that
  `scripts/instalar-runner.ps1` pins. `.env` with `POWERSHELL_TELEMETRY_OPTOUT=1`.
- **Registration token:** `gh api -X POST repos/gdesousa-dev/MultiAgentG/actions/runners/registration-token --jq .token`
  into a variable, and from there into `ACTIONS_RUNNER_INPUT_TOKEN`, which `config.cmd`
  reads without the token going through the command line; it is cleared in a `finally`.
- **Task `mag-runner`:** at logon, with the owner's user and
  `RunLevel Limited`, with no time limit and 999 start retries;
  it launches `powershell.exe -NoProfile -WindowStyle Minimized -Command "$env:Path = 'C:\Program Files\Git\bin;' + $env:Path; & .\run.cmd"`
  in `D:\ci\runners\mag`. The window is minimized, not hidden: the workstation's
  antivirus denies logon tasks with `-WindowStyle Hidden`
  (measured on 2026-09-29 with the other runners of the machine). **Closing that
  window kills the runner**; it is relaunched with `Start-ScheduledTask mag-runner`.
- **`sh` on `PATH`:** on Windows the runner does not read `.path` (only Linux's
  `env.sh` and `runsvc.sh` use it) and applies `.env` literally, without expanding
  variables, so a `PATH=` line would replace the whole `PATH`. That is why
  `C:\Program Files\Git\bin` is prepended in the task itself and the user's
  global `PATH` is not touched.
- **Trust boundary:** since 2026-12-22 this repo's `CI` does not run here; the
  workflow it sends to this runner is `loop-post-pr`, dispatched by hand. A job
  here runs with the owner's user, who has access to their `.env`, to
  `MultiAgentG.gitcredentials` and to the `gh` session, and any workflow file
  that names the runner's labels can send one, a file changed on a branch or in
  a PR included. So write permission on the repo amounts to running code as the
  owner on that PC. Today three things bound it: the repo is private, there are
  no other collaborators and `run_workflows_from_fork_pull_requests` is `false`
  (API `actions/permissions/fork-pr-workflows-private-repos`, checked on
  2026-10-01). The `if:` of `tests.yml` is not one of them: a PR can delete it.
  **If the repo goes public or a collaborator joins, the runner is unregistered
  first.**
- **Unregistering:** `Unregister-ScheduledTask mag-runner`, stop the
  `Runner.Listener`/`Runner.Worker` of `D:\ci\runners\mag` (`.\scripts\runner-listeners.ps1` lists which
  Listeners are this installation's, by path: P-107), ask for the removal
  token (`.../actions/runners/remove-token`), pass it through
  `ACTIONS_RUNNER_INPUT_TOKEN` to `config.cmd remove` and delete the folder
  (unregistering through that variable has not been tested yet; if it fails, `gh api -X
  DELETE repos/gdesousa-dev/MultiAgentG/actions/runners/<id>`).
- `scripts/instalar-runner.ps1` reproduces this setup since 2026-10-01
  (P-098): the token reaches `config.cmd` through `ACTIONS_RUNNER_INPUT_TOKEN` when
  registering and unregistering, `-Zip` uses an already downloaded ZIP (same sha256), and the
  task is the one above (minimized `powershell.exe`, `-GitBin` prepended to
  `PATH`, `RunLevel Limited`, 999 retries). For this workstation:
  `.\scripts\instalar-runner.ps1 -Directorio D:\ci\runners\mag -Zip D:\ci\descargas\actions-runner-win-x64-2.337.0.zip`.
  It still has to be really tested (unregister and register again).

## Checking that it works

The self-hosted runner is checked with a post-PR round (next section); `CI`
runs on GitHub-hosted runners and says nothing about this machine.

```powershell
gh workflow run CI
gh run watch
```

A healthy `CI` run has the four jobs of the matrix with steps that advance. A job with
0 steps that fails within seconds means GitHub did not start it (billing), not
that the workflow is wrong: read it in the check-run annotations.

## Post-PR round

`loop-post-pr` (manual) needs to know what the PR changed: a CI checkout is
clean and, without refs, `mag loop-post-pr` only looks at what is uncommitted (a scope of 0
files, P-061). That is why `base` is required and `head` optional (empty =
`HEAD`); the checkout brings the whole history, so any ref that
exists in the clone works (remote branches such as `origin/main`, not `main`):

```powershell
gh workflow run loop-post-pr -f pr=17 -f base=HEAD^1      # after a merge: what the PR brought
gh workflow run loop-post-pr -f pr=17 -f base=origin/main -f head=origin/feat/x
```

The round prints `alcance: N ficheros (base...head)`; if it says
`cambios sin commitear`, the refs did not arrive.

## Maintenance

- **Upgrading the runner:** change `$RunnerVersion` and `$RunnerSha256` in
  `scripts/instalar-runner.ps1` together (GitHub publishes the hash in the release
  notes) and run it again.
- **Unregistering:** with a removal token in `MAG_RUNNER_TOKEN`,
  `.\scripts\instalar-runner.ps1 -Quitar`.
- **Persistent versus ephemeral:** a persistent runner shares disk between
  jobs. It is fine for a private repo with trusted collaborators; for third-party
  code use `-Efimero` on a clean VM.

## One CI at a time on this machine (owner, 2026-10-27)

This PC hosts the self-hosted GitHub Actions runners of several of the owner's repos (D:\ci\runners\: claude, web, bot, app, equity, mag). Each runner takes jobs for its own repo, so without a shared rule six CI runs could use the machine at once.

The rule: **only one CI runs on this machine at a time**. A job that finds the machine busy waits for the running one's turn (it queues behind it), it does not run in parallel. The CI of another-project (the repo of this machine's agent tooling, runner claude) runs on this PC too and it was added to the rule on 2026-10-27.

How it works: a job that takes part in the rule takes this machine's single CI slot at its first step (`pwsh scripts/ci-slot.ps1 -Action wait`) and releases it at its last (`-Action release`), with a lock file at `%LOCALAPPDATA%\ci-one-at-a-time.lock`. **Every repo of this PC that takes the slot must use the same file path and the same protocol.** A lock left behind by a killed job is taken over after 90 minutes, and a job that cannot get the slot in 60 minutes fails instead of piling up.

In this repo nothing takes the slot since 2026-12-22: `tests.yml` runs on GitHub-hosted runners, and `loop-post-pr`, which does run on this machine, has no ci-slot step, so neither it nor local work waits for the slot or holds it. `scripts/ci-slot.ps1` has no caller here. Before dispatching the loop or starting a heavy local run, run the check of the next section.

To apply it to another repo of this machine, add the two steps to each job of its workflow (first step: take the slot; last step: release it, with `if: always()`), and record the repo in this section's list.

Repos with the rule: another-project, which runs its CI on this PC and must obey it; MultiAgentG no longer takes the slot (see above). The platform (another-project, another-project, another-project, another-project, another-project) and another-project still run without it until the same two steps are added to their workflows.
## Before starting a CI on this machine (owner, 2026-10-27)

The lock above only binds the repos that use it. Before triggering or launching anything that loads the machine the same way a CI does — a push that starts a CI, a workflow_dispatch, a full suite, the canvas gate — check that no CI is already running on this PC, for ANY repo:

1. Get-Process Runner.Worker — one such process means a job is executing RIGHT NOW. If it exists, wait: a second CI on this machine doubles the load and both fail, the timing-sensitive tests (test_automat_servicio / P-102 family) fail first and unpredictably.
2. Test-Path (Join-Path C:\Users\user\AppData\Local 'ci-one-at-a-time.lock') — the slot of the rule above, held by the repos that take part in it.
3. gh run list -R <each repo of this PC> --limit 2 filtered by in_progress and queued — a queued run is already waiting for the machine and does not need company.

If none of the three shows anything, the machine is free and the CI may start. If something is running, the new work waits (or is launched as a queued run after it). This check is part of the same rule, not an optional courtesy: the failure it prevents looks like a bug in the code and is not.

## The runner needs pwsh in its PATH (P-104, 2026-10-28)
The vendored terminal probes pwsh.exe, pwsh, powershell.exe and powershell with a 5-second timeout each, and powershell.exe takes 5.89 s with this machine loaded (measured at 100 % CPU), so if pwsh.exe is not found first the probe exhausts all four candidates and the conversation tests fail with PowerShell is not available on this system. pwsh starts in about 1.5 s under the same load.
The task starts the runner before the owner profile loads its PATH, so the user WindowsApps folder (where the pwsh alias lives) is not in it. Two things keep pwsh reachable, both in force since 2026-10-28:
1. scripts/instalar-runner.ps1 prepends Git bin AND the WindowsApps folder of the user to the task PATH (its test requires it). This applies to every new install of the runner.
2. The registered task PATH could not be changed without the owner password (schtasks /change asks for it), so the runner .env at D:/ci/runners/mag/.env carries the full PATH with those two folders first. The runner reads .env when it starts, so after changing it the runner has to be restarted (schtasks /end and /run on the task), and a .env PATH line replaces the whole PATH for the jobs: keep it complete.
  That restart is not a remedy for the ghost state either: with duplicate Listeners, /End only ends the task's own process tree and the duplicates survive it. See the next section.

## The ghost state: several Listeners, not one dead one (P-107, 2026-11-11)

GitHub shows the runner `busy: true, status: online` with no `Runner.Worker` doing any work, the `_diag` log frozen for more than an hour and the machine idle? The runner is not dead, and running the task again makes it worse: the ghost state is **several `Runner.Listener.exe` processes competing for the same runner session** (`A session for this runner already exists ... Sleeping for 30 seconds before retry`). Each `schtasks /Run /TN mag-runner` stacks one Listener more, because `schtasks /End` only terminates the task's own process tree.

The probe lists them and ends nothing:

```powershell
.\scripts\runner-listeners.ps1                                # this installation: D:\ci\runners\mag
.\scripts\runner-listeners.ps1 -Directorio D:\ci\runners\mag
```

For every Listener it prints the pid, when it started, its executable path and which installation it belongs to. Exit codes: `0` with 0 or 1 Listener of this installation, `1` with two or more of them (the ghost state), `2` when a Listener's path cannot be read from here, so a duplicate of this installation cannot be ruled out. The classification is **by executable path, never by process name**: this PC hosts the runners of several of the owner's repos (claude, web, bot, app, equity, mag), and only the ones under `-Directorio` are this installation's problem.

Leaving exactly one Listener:

1. `schtasks /End /TN mag-runner`: it ends the task's own process tree, nothing else.
2. End the duplicate Listeners of `D:\ci\runners\mag`. From a session that can (see below), or let the installer do it: `scripts\instalar-runner.ps1` cleans them **before registering** with the functions of `scripts\runner-listeners.ps1`, selected by installation directory — the oldest Listener, the one holding the session, stays — never touching another repo's runner, and reporting the pids it could not end instead of failing. The probe tells you which ones are this installation's when you do it by hand.
3. `schtasks /Run /TN mag-runner`: now the single Listener takes the session and the queue moves.

`schtasks /End` plus `/Run` alone **does not work** while the duplicates of another principal live: they survive the `/End` and keep holding the session, so the runner stays busy with no job. Ending them from an unelevated session answers `Access is denied`: that is an elevated shell (owner) action, and P-107 records the pids waiting for it. A reboot also clears them, and it is the other owner-side remedy.

Reinstalling leaves a single operating instance: with `.runner` present the registration is kept (P-098) and the cleanup still runs before it, so reinstalling an already-installed runner ends its duplicate Listeners too. `.\scripts\instalar-runner.ps1 -Quitar` does not clean them: after it, check the probe.
