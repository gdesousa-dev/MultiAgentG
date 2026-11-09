# Spec 012 · Supply chain

- **Status:** approved
- **Approval:** granted by the owner's queue decision of 2026-11-07 with the commercial Authenticode signature removed as a requirement (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 2, row P-029)
- **Topic:** what the setup and `mag install-agent` deliver can be verified: a first clone that does not depend on prior credentials, agents pinned by the hash the owner decides, and the release bundle that replaces the discarded signature.
- **Ticket:** —
- **Decisions:** [ADR-0012](../../adr/0012-installer-installs-needed-third-party-clis-asking-first.md), [ADR-0033](../../adr/0033-agents-without-a-verifiable-package-left-out-of-the-catalog.md), [ADR-0062](../../adr/0062-installer-ships-the-window-built-and-pins-the-version.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-11-09 | P-029 part b closed by the owner's product decision: no commercial Authenticode certificate, and every release carries artifact, SHA-256, version, tag, commit, notes and verification instructions. P-029 part c (private repo versus F1's clone credentials) and P-063 (a per-agent hash beside the registry's `integrity`) stay in the revision | `tasks-r1.md` | part b implemented on `fix/p029b-release-traceability`, awaiting CI |

## Why

- **The setup is unsigned and F1's clone needs credentials (P-029).** The repo is private (`gh repo view`: `isPrivate: true`), so F1 on a clean machine needs git credentials to clone. Already done on 2026-10-05 (`0aad02a2`): the installation engine and the window ship inside the setup and nothing is downloaded from `main`; F1 leaves the program at the commit or tag the setup was built with (`/DMagRef`). Since `00a0dd00`, F1 runs `clone`/`fetch` with `GIT_TERMINAL_PROMPT=0`: without credentials it fails at once and says to sign in to GitHub.
- **Part b (the signature) is closed by a product decision, not by buying a certificate.** The owner decided on 2026-11-07 (see below) that no Authenticode certificate is bought: MultiAgentG is free, and the lack of a commercial signature does not block a Release. What replaces the signature is that each Release carries its own proof — the artifact, its SHA-256, the version, the tag, the exact commit, the notes and the instructions to verify what was downloaded — implemented by `scripts/release-manifest.ps1` and wired into `scripts/build-setup.ps1`, with `tests/scripts/test_release_manifest.py` failing when any of them is missing or when the instructions do not detect a tampered artifact.
- **Installed agents carry no pinned hash (P-063).** `agents.especificacion` pins the version but no hash of its own: npm checks the `integrity` the registry publishes (trust in the registry) and `uv tool install` receives only `package==version`; npm's install scripts are third-party code (which is why the package manager receives no `MAG_*`). Already done (`f4947fbe`): each agent of `domain/agents.py` carries its exact version, with no default, and `install-agent` installs `package@version` (npm) or `package==version` (uv), never "the latest" (`tests/multiagentg/test_agentes_catalogo.py`).

## Product decision · no commercial Authenticode certificate (owner, 2026-11-07, P-029)

Recorded in `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 2, row P-029:

> **P-029 · Firma y distribución — Decisión definitiva: no comprar certificado Authenticode.** MultiAgentG será completamente gratuito. La ausencia de firma comercial no bloqueará una Release. Cada Release incluirá: artefacto; SHA-256; versión; tag; commit; notas; instrucciones de comprobación. P-029 parte b deberá cerrarse mediante esta decisión de producto documentada. Se aprueba spec 012 r1 con la firma comercial eliminada como requisito.

Consequences that this spec owns:

- No Authenticode certificate is bought, now or later, and the absence of a commercial signature **does not block a Release**.
- Every Release carries the seven things above, reproducibly and verifiably, and the release of an artifact that lacks any of them fails instead of being published by hand.
- The user's check is the SHA-256 comparison printed in the release notes; those instructions are verified by executing them in CI, not by reading them.

## How a release carries the seven things

1. `scripts/build-setup.ps1` builds the setup with ISCC and then runs `scripts/release-manifest.ps1`, which leaves next to the installer `installer/Output/<artifact>.sha256`, `installer/Output/release-<version>.json` (the manifest) and `installer/Output/release-notes-<version>.md` (the notes, with the "Verify before running" section). The manifest's version is `pyproject.toml`'s (the repo's single source, ADR-0058), the tag defaults to `v<version>` and the commit is `HEAD` or the one `-Ref` resolves to.
2. Before publishing, `powershell scripts/release-manifest.ps1 -Verify -Manifest installer/Output/release-<version>.json` recomputes the artifact's hash and fails if the release lacks the hash, the version, the tag or the commit, or if the artifact does not match.
3. The GitHub Release publishes the artifact together with the `.sha256` file, the manifest and the notes; the user verifies the download with the command the notes print.

There is no release automation in this repo yet (no workflow, no `gh release` script): the bundle and its pre-publish gate are what this revision adds, and the publishing step stays the owner's until a workflow exists.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-029 part b: no commercial Authenticode certificate is bought, and every release carries the artifact, its SHA-256, the version, the tag, the commit, the notes and the instructions to verify the download. | a release without any of them fails: the generator writes nothing and `release-manifest.ps1 -Verify` fails; the instructions are executed and detect a tampered artifact (`tests/scripts/test_release_manifest.py`). |
| R2 | r1 | P-029 part c: as the owner decides at step 3, the repo becomes public or the setup carries the program's tree. | an installation on a clean machine without prior credentials. |
| R3 | r1 | P-063: as the owner decides at step 3, a hash per agent is pinned in `domain/agents.py`, or the risk (fixed version plus the registry's `integrity`) is accepted and documented. | a test that fails if an agent is installed without the decided hash, or the decision not to pin it written down (the entry names `MEMORIA.md`, which spec 006 retired; its decisions now live in `docs/adr/`). |

## Out of scope

- P-029 part a, the pinned versions of the uv, Ollama and Git hashes (spec 004 r2).
- `main`'s protection (P-010, spec 007).

## Final validation

Pending.
