# Spec 010 · Git hardening

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 12; needs the owner's approval before work)
- **Topic:** the git that mag and the vendor launch runs no filter driver, network helper or hook the agent can plant in a repository's configuration.
- **Ticket:** —
- **Decisions:** [ADR-0041](../../adr/0041-bypass-mode-asks-nothing.md), [ADR-0042](../../adr/0042-find-delete-tar-chmod-and-git-filters.md), [ADR-0044](../../adr/0044-git-launched-by-mag-and-the-vendor-runs-no-repo-config.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-096 (race between reading the git filters and launching git), P-090 (the vendor's network git runs `core.sshCommand`, `credential.helper`, `core.askPass` and `uploadpack.packObjectsHook`) | `tasks-r1.md` | not opened |

## Why

- **A driver can slip in between reading the filters and launching git (P-096).** `git_seguro.endurecer` reads the filter configuration (`git config --get-regexp '^filter\.'`) and then launches git with one `-c` per driver; in the milliseconds between the two, a process of the agent that rewrites `.git/config` can add a driver that is not annulled (by design, documented in the docstring of `git_seguro.py`).
- **The vendor's network git runs helpers (P-090).** With git 2.43, in a separate process with the vendor: `core.sshCommand`, `credential.helper` and `core.askPass` ran with `git remote show origin`, which `GET /api/git/changes` launches when `origin/HEAD` is missing; `uploadpack.packObjectsHook` from `~/.gitconfig` ran with the `git fetch origin` of a local remote (`worktree: true`). Emptying them breaks legitimate remotes (`-c core.sshCommand=` makes `ls-remote` fail), and `-c` does not reach the local `upload-pack`.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-096: the race is closed as the owner decides at step 3: `edit */.git/config deny` by default (the pending alternative of [ADR-0041](../../adr/0041-bypass-mode-asks-nothing.md)), or git launched with a fixed filter configuration (`GIT_CONFIG_NOSYSTEM` and a controlled `-c include`). Passing the overrides through `GIT_CONFIG_COUNT` in the same exec does not close it on its own. | a race test that rewrites the configuration in a loop during `/api/git/changes` and does not create the marker. |
| R2 | r1 | P-090: as the owner decides at step 3: (a) the vendor's git without network (`-c protocol.allow=never`; the worktree's `fetch origin` and the default branch are lost, which the vendor already tolerates with a warning); (b) an allowlist of helpers and a fixed `ssh`; or (c) documented as a limit. | traps for `sshCommand`, `credential.helper` and `askPass` that create no marker. |

## Out of scope

- The git options, hooks and filters already turned off ([ADR-0042](../../adr/0042-find-delete-tar-chmod-and-git-filters.md), [ADR-0044](../../adr/0044-git-launched-by-mag-and-the-vendor-runs-no-repo-config.md)).
- `infrastructure/git/`, which has no production caller and does not go through `git_seguro.endurecer` (P-034, spec 013).

## Final validation

Pending.
