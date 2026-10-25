# Spec 013 · Dead code

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 13; needs the owner's approval before work)
- **Topic:** every module either has a production caller or is deleted with its tests, and each concern shared with the vendor has a single source of truth.
- **Ticket:** —
- **Decisions:** [ADR-0009](../../adr/0009-hexagonal-substance-through-r4-r6.md), [ADR-0011](../../adr/0011-vendored-agent-server-behind-mag.md), [ADR-0031](../../adr/0031-agent-server-mount-authorize-removed.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 and spec 006 r2 (step 4, which inventories P-034 again) of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-034 (code without a production caller and two sources of truth with the vendor; inventory item 33, which adds the `git clone` without `--` of `git/cached_repo.py:76` and the unconfined `/admin/api/files` of `api/server.py:297-315` from `docs/audits/HARDENING.md:52-53`) | `tasks-r1.md` | not opened |

## Why

- **Code without a production caller, and duplicates of the vendor (P-034).** Found on 2026-09-30 by an audit that searched for callers: only tests exercise `application/repomap` plus `infrastructure/repomap`, `application/loops`, `infrastructure/git`, `runner`, `sidecar`, `brain_hooks` (`TomlHookGate` never instantiated) and the stub `infrastructure/api/server.py` (`start_turn` does nothing, `:277-285`), about 7,000 lines. Duplicates with the vendor: git, loop detector, classifier and confirmation, patching, commands versus skills, hooks, permissions, modes, `/v1/chat/completions`, brains versus LLM profiles, vault versus the secret store. Updated on 2026-09-30: `KNOWN_AGENTS` is a single source in `domain/agents.py`; `classify_command` and `ConfirmRisky` have a production caller in the execution gate; `AgentServerMount.authorize()` was removed; `infrastructure/git/` does not go through `git_seguro.endurecer`, so if it is wired, it has to.
- **The evidence is partly stale.** `TomlHookGate` is now created at `src/multiagentg/presentation/cli.py:1263` (and at `src/multiagentg/infrastructure/agent_server/agent_server.py:575`), so the list above is re-checked by spec 006 r2 before this revision opens.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-034: each module of the list, as spec 006 r2 re-checks it, is either wired into production or deleted together with its tests, and each concern duplicated with the vendor keeps a single source of truth; a wired `infrastructure/git/` goes through `git_seguro.endurecer`. | `mag capas --check` and the suite green after each removal; the commit cites P-034. |

## Out of scope

- The vendored code itself ([ADR-0011](../../adr/0011-vendored-agent-server-behind-mag.md)).
- What `/v1/chat/completions` forwards (P-032, spec 001 r3).

## Final validation

Pending.
