# Spec 012 · Supply chain

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 12; needs the owner's approval before work)
- **Topic:** what the setup and `mag install-agent` deliver can be verified: a signed setup, a first clone that does not depend on prior credentials, and agents pinned by the hash the owner decides.
- **Ticket:** —
- **Decisions:** [ADR-0012](../../adr/0012-installer-installs-needed-third-party-clis-asking-first.md), [ADR-0033](../../adr/0033-agents-without-a-verifiable-package-left-out-of-the-catalog.md), [ADR-0062](../../adr/0062-installer-ships-the-window-built-and-pins-the-version.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-029 parts b (Authenticode signature of the setup) and c (private repo versus F1's clone credentials), P-063 (a per-agent hash beside the registry's `integrity`) | `tasks-r1.md` | not opened |

## Why

- **The setup is unsigned and F1's clone needs credentials (P-029).** The repo is private (`gh repo view`: `isPrivate: true`), so F1 on a clean machine needs git credentials to clone. Already done on 2026-10-05 (`0aad02a2`): the installation engine and the window ship inside the setup and nothing is downloaded from `main`; F1 leaves the program at the commit or tag the setup was built with (`/DMagRef`). Since `00a0dd00`, F1 runs `clone`/`fetch` with `GIT_TERMINAL_PROMPT=0`: without credentials it fails at once and says to sign in to GitHub. Left: the Authenticode signature of the setup (part b), the repo's visibility (part c), protecting `main` (P-010, spec 007) and the pinned versions of the uv, Ollama and Git hashes (part a, spec 004 r2).
- **Installed agents carry no pinned hash (P-063).** `agents.especificacion` pins the version but no hash of its own: npm checks the `integrity` the registry publishes (trust in the registry) and `uv tool install` receives only `package==version`; npm's install scripts are third-party code (which is why the package manager receives no `MAG_*`). Already done (`f4947fbe`): each agent of `domain/agents.py` carries its exact version, with no default, and `install-agent` installs `package@version` (npm) or `package==version` (uv), never "the latest" (`tests/multiagentg/test_agentes_catalogo.py`).

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-029 part b: the setup is signed (Authenticode). | an altered setup does not run (signature). |
| R2 | r1 | P-029 part c: as the owner decides at step 3, the repo becomes public or the setup carries the program's tree. | an installation on a clean machine without prior credentials. |
| R3 | r1 | P-063: as the owner decides at step 3, a hash per agent is pinned in `domain/agents.py`, or the risk (fixed version plus the registry's `integrity`) is accepted and documented. | a test that fails if an agent is installed without the decided hash, or the decision not to pin it written down (the entry names `MEMORIA.md`, which spec 006 retired; its decisions now live in `docs/adr/`). |

## Out of scope

- P-029 part a, the pinned versions of the uv, Ollama and Git hashes (spec 004 r2).
- `main`'s protection (P-010, spec 007).

## Final validation

Pending.
