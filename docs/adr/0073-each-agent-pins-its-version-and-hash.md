# ADR-0073 · Each agent pins its version and its hash

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

`mag install-agent` installs third-party code, and that code runs on this machine. Until
P-063 the catalog fixed the exact version of each agent (`package@version` in npm,
`package==version` in uv) but no hash of its own, so the only integrity check was the one
the package manager does: npm verifies the `integrity` the registry publishes for each
tarball, and `uv tool install` receives only the pinned version (`PROBLEMS.md`, row
P-063). The problem's verification left two ways out — a test that fails when an agent is
installed without the decided hash, or the decision not to pin it written as an ADR in
`docs/adr/` — and the owner took the first: PR #48 (`d0e23f58`) put the code on `main` on
2026-11-07. Four comments in the code were already citing an ADR-0073 that did not exist;
this record closes that gap.

The catalog is the single source of truth of the agents: `mag doctor` (which agents are in
the PATH), `mag install-agent` and `mag uninstall` read this same table
(`src/multiagentg/domain/agents.py:1-17`), so the hash is pinned in one place and is not
copied into the installer or the doctor.

## Decision

Each agent of the catalog carries its exact version and its exact hash
(`src/multiagentg/domain/agents.py:44-53`), both mandatory and with no default value: an
agent that cannot be described with package, manager, executable, version and hash does
not enter (`:12-17`).

Before running the manager, `mag install-agent` asks the registry what it publishes today
for that version and compares it with the pinned hash
(`src/multiagentg/application/agent_install.py:130-159` and `:195-203`). If it does not
match, or the registry does not answer, or the registry publishes no hash, nothing is
installed and the manager is never launched: no code of unverifiable provenance is
installed or run (criterion 4 of the owner's record of 2026-11-07).

How the hash is asked depends on the manager, and there is no third path:

- **npm** — through the manager itself: `comando_integridad`
  (`src/multiagentg/domain/agents.py:179-192`) runs
  `npm view <package>@<version> dist.integridad`, which prints the same `integrity` value
  with which `npm install` verifies the tarball, against the registry the user has
  configured (`.npmrc`).
- **uv** — PyPI's JSON, read before installing, because `uv tool install` has no `--hash`
  nor any subcommand that shows the hash of a version (checked in
  `uv tool install --help`, uv 0.12.15): `comando_integridad` returns `None`
  (`agents.py:190-192`) and the boundary reads
  `https://pypi.org/pypi/<package>/<version>/json`
  (`src/multiagentg/infrastructure/installer/entorno.py:65-76`), through the port
  `EntornoAgentes.integridad_publicada` (`agent_install.py:78-84`).

The published value is read with one rule per manager, not per platform: `hash_publicado`
(`agents.py:201-212`) takes npm's SRI (`sha512-…`, `:196`) and, for PyPI, the sha256 of the
artifact `uv tool install` would take from that version — the universal wheel
`*-none-any*.whl` when it is published, the sdist otherwise (`_digest_de_pypi`,
`:215-235`) — so one catalog value is valid on every platform.

What the manager verifies is its own, and what this use case verifies is its own: after
installing, the executable exists in the PATH and answers its check command
(`agent_install.py:1-17`). `--dry-run` does not consult the registry: it only shows the
command it would run (`:188-193`). The manager's process receives no `MAG_*` variable,
because its install scripts are third-party code
(`src/multiagentg/infrastructure/installer/entorno.py:16-27`).

Raising a version or a hash is a code change, with its commit: the values are measured
against the registry and written in the catalog, and `mag install-agent` never installs
"the latest" (`agents.py:60-66`). The six versions exist in their registry and the hashes
were measured on 2026-11-06 (`:60-64`); the query is bounded to 60 s
(`agent_install.py:40`).

## Consequences

The code is on `main` since PR #48 (`d0e23f58`, commits `26a9fa56`, `5bd8e063` and
`27d97d94`): the catalog carries six agents with version and hash, and the use case
rejects an install whose published hash differs from the pinned one
(`tests/multiagentg/test_install_agent.py:105`), whose registry does not publish it
(`:120`) or does not answer. The catalog guard proves the fields are mandatory without
silencing the type checker (`tests/multiagentg/test_agentes_catalogo.py`).

P-063's verification asked for either a test or an ADR in `docs/adr/`: the test exists and
this ADR records the decision, so the decision half of the problem is closed. Bumping a
version now requires measuring its hash in the same change, which is the cost of the rule
and the reason the values are dated in the catalog.

## Alternatives discarded

Trusting only the registry's `integrity` (pinned version, no hash): the reading P-063
recorded and the owner rejected — npm's install scripts are third-party code, which is why
the manager receives no `MAG_*` variable.
Pinning the hash only for npm and leaving uv to the version: `uv tool install` accepts no
hash, so the digest is read from PyPI before installing instead of waiving the check.
One hash per platform (the wheel of each system): it would force maintaining a value per
platform, against the rule of a single source of truth.

## Sources

- `PROBLEMS.md`, row P-063 (the problem, its evidence and its verification).
- PR #48 merged into `main` on 2026-11-07 (`d0e23f58`): commits `26a9fa56` (pin the
  version and the hash of each agent), `5bd8e063` and `27d97d94` (its tests).
- `src/multiagentg/domain/agents.py:1-17`, `:12-17`, `:44-53`, `:60-66`, `:162-176`,
  `:179-192`, `:196-235`.
- `src/multiagentg/application/agent_install.py:1-17`, `:40`, `:78-84`, `:130-159`,
  `:188-203`.
- `src/multiagentg/infrastructure/installer/entorno.py:16-27` and `:65-76`.
- `tests/multiagentg/test_install_agent.py:95`, `:105`, `:120`, `:142` and `:153`;
  `tests/multiagentg/test_agentes_catalogo.py`.
- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md:12-25` (criterion 4,
  "no code of unverifiable provenance is installed or run").
