# Spec 013 · Dead code

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 13; refreshed on 2026-10-30 against `main` `95848411`; needs the owner's approval before work)
- **Topic:** every module either has a production caller or is deleted with its tests, and each concern shared with the vendor has a single source of truth.
- **Ticket:** —
- **Decisions:** [ADR-0009](../../adr/0009-hexagonal-substance-through-r4-r6.md), [ADR-0011](../../adr/0011-vendored-agent-server-behind-mag.md), [ADR-0031](../../adr/0031-agent-server-mount-authorize-removed.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index (step 4 is closed: spec 006 r2 was merged as PR #36 and it is the one that re-checked P-034)

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-10-30 | P-034: the modules with no production caller measured at `95848411` (`application/loops`, `infrastructure/git`, `infrastructure/runner`, `infrastructure/sidecar`, the `repomap` cluster of `infrastructure/repomap` + `application/repomap`, and the stub app of `infrastructure/api/server.py`), each either wired into production or deleted with its tests, and each concern duplicated with the vendor resolved to a single source of truth | `tasks-r1.md` | not opened |

## Why

- **Code without a production caller (P-034), re-measured on 2026-10-30 at `main` `95848411`.** The audit of 2026-09-30 named about 7,000 lines; the measurement that replaces it walks every production file under `src/multiagentg` (147 files) and counts, for each package, the imports that come from outside it. Six packages have none:

  | Package | Files | Lines | What its only references are |
  |---|---|---|---|
  | `application/loops` | 4 | 548 | nothing outside it imports it |
  | `infrastructure/git` | 10 | 2085 | nothing outside it imports it, and it does not go through `git_seguro.endurecer` (only `agent_server.py:1151`, `mag_api.py:348` and `ops_historial.py:20` do) |
  | `infrastructure/repomap` | 3 | 226 | nothing outside it imports it |
  | `application/repomap` | 4 | 1126 | its only production caller is `infrastructure/repomap/cache.py`, which nothing calls, so the whole `repomap` cluster (7 files, 1352 lines) is dead |
  | `infrastructure/runner` | 4 | 390 | nothing outside it imports it |
  | `infrastructure/sidecar` | 2 | 82 | nothing outside it imports it |

  Measured total: 27 files and 4457 lines, not the 7000 the 2026-09-30 estimate said.
- **The stub app of `infrastructure/api/server.py` is also dead.** `create_app` (`server.py:95`) builds the `/admin/api/code/*` surface, including `start_turn` (`:278-286`), which answers a fake 202 by its own comment ("In real impl, would start a run via service"). Only tests create that app (`test_ui_vendored.py`, `test_api_files.py`, `test_auth_no_ascii.py`) and no client in the canvas calls those routes; production starts `agent_server.create_app_for_mag` (`cli.py:585`, `:611`). `ServerConfig` is the one thing in the file that production uses (`cli.py:540`).
- **Two items of the old list are no longer true and come off it.** `brain_hooks` is instantiated in production (`cli.py:1263`, `agent_server.py:575`; ADR-0067), and the `git clone` without `--` and the unconfined `/admin/api/files` of `infrastructure/git/cached_repo.py` and `api/server.py` were fixed by spec 006 r3 (PC-06). `KNOWN_AGENTS` is a single source in `domain/agents.py` and `classify_command`/`ConfirmRisky` have their caller in the execution gate, as the 2026-09-30 update already said.
- **Duplicates with the vendor still to resolve per concern:** git, loop detector, classifier and confirmation, patching, commands versus skills, hooks, permissions, modes, `/v1/chat/completions`, brains versus LLM profiles, vault versus the secret store. This revision decides each one with the owner's decision of step 3 and leaves a single source of truth.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-034: each package of the table above (`application/loops`, `infrastructure/git`, `infrastructure/runner`, `infrastructure/sidecar`, the `repomap` cluster) and the stub app of `infrastructure/api/server.py` ends the revision either wired into production or deleted together with its tests, as the owner decides per module in step 3; each concern duplicated with the vendor keeps a single source of truth; a wired `infrastructure/git/` goes through `git_seguro.endurecer`. | `mag capas --check` and the suite green after each removal; the commit cites P-034. |

## Out of scope

- The vendored code itself ([ADR-0011](../../adr/0011-vendored-agent-server-behind-mag.md)).
- What `/v1/chat/completions` forwards (P-032, spec 001 r3).

## Final validation

Pending.
