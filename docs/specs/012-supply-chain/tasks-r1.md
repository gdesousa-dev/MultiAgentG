# Tasks r1 · Spec 012 · Supply chain

- **Status:** in progress (part b implemented on `fix/p029b-release-traceability`, awaiting CI)
- **Approval:** `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 2, row P-029 (spec 012 r1 approved with the commercial Authenticode signature removed as a requirement)
- **Decisions:** the product decision recorded in the spec's "Product decision" section

## Tasks

| ID | Task | Status | Evidence |
|---|---|---|---|
| R1 | P-029 part b: no commercial Authenticode certificate; every release carries artifact, SHA-256, version, tag, commit, notes and verification instructions | done on the branch | `scripts/release-manifest.ps1` (the bundle and its `-Verify` gate), `scripts/build-setup.ps1:97-116` (wired), `tests/scripts/test_release_manifest.py` (fails without any of them; the instructions are executed) |
| R2 | P-029 part c: as the owner decides at step 3, the repo becomes public or the setup carries the program's tree | pending | P-029 still open in `PROBLEMS.md`; the repo is private (`gh repo view`: `isPrivate: true`) |
| R3 | P-063: as the owner decides at step 3, a hash per agent is pinned in `domain/agents.py`, or the risk is accepted and documented | pending | P-063's own entry in `PROBLEMS.md`; the fixed version per agent is already done (`f4947fbe`) |
