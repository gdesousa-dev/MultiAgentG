# ADR-0054 · No Dependabot: CI audits the dependencies as the seventh gate

- **Status:** in force
- **Date:** 2026-10-01 · **Decides:** owner

## Context

One of the owner's decisions of 2026-10-01 (section "puesto local"). The owner does not want emails he is going to ignore; he wants CI to warn and the agent to fix it.

## Decision

No Dependabot; CI audits the dependencies. `.github/dependabot.yml` is deleted and its pull requests are closed; a CI job (`dependencias`) runs `pip-audit` (Python) and `npm audit` (canvas) on every pull request and on `main`. It is the seventh gate and it blocks the merge: nothing is merged with known vulnerabilities that are not fixed or not accepted in writing with a reason. The canvas lock may be updated in what is vulnerable (without major jumps), recording it in its manifest.

## Consequences

It amends [ADR-0027](0027-original-canvas-lock-verified-by-hash.md): the canvas lock may be updated in what is vulnerable.

## Alternatives discarded

Dependabot: its emails would be ignored.

## Sources

- `MEMORIA.md:93` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:115-122` at the base commit `4247b06d`.
- `AGENTS.md:105` at the base commit `4247b06d`. It says "decisión del dueño, 2026-10-01".
