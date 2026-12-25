# Tasks r1 · Spec 038 · Loopback pairing QR

- **Status:** open
- **Spec:** `spec.md`, revision r1; design in `design.md`
- **Developer:** one; production matrix, both CLI mounts and the independent Canvas decode are one evidence chain
- **Branch:** `feat/038-pair-qr`, explicit base `origin/main` at `dd0f0f75`, worktree `.claude/worktrees/pair-qr`
- **Audit after this revision:** final

## Tasks

| ID | Task | Files it touches | Zone | Requirements | Skills | Status | Commit |
|---|---|---|---|---|---|---|---|
| T1 | Implement the shared QR/matrix helper, both pairing outputs, total safe fallback, the sole production fixture, qrcode 8.2 and the first synchronized runtime release | `src/multiagentg/infrastructure/agent_server/pair_qr.py`, `presentation/cli.py`, `emparejamiento.py`; `tests/multiagentg/test_pair_qr.py`, `test_emparejamiento.py`, `test_agent_server_mount.py`; `tests/fixtures/pair-qr/matrix.json`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Auth or security, API contract, Dependencies, Cross-cutting configuration | R1–R4, R5 (Python), R6 | test-driven-development, systematic-debugging, work-unit-commits | done | 652a7b9e |
| T2 | Add the dev-only independent Canvas decoder, jsQR 1.4.0, notices, manifest, guide and the second synchronized release | `vendor/agent-canvas/src/fixtures/pair-qr/pair-qr.test.ts`, `vendor/agent-canvas/package.json`, `package-lock.json`; `tests/multiagentg/test_vendor_manifiesto.py`; `THIRD_PARTY_NOTICES.md`, `LICENSES/`; `docs/guides/pair-signin.md`; `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Dependencies, CI workflows and the scripts they call, Cross-cutting configuration | R3, R5 (Canvas), R6 | test-driven-development, work-unit-commits | done | 2470c16b |
| T3 | Rounds 1 and 2: audits 1 and 2. **The auditor does it** | — | — | all | — | done | — |

Skills for the brief: `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `work-unit-commits`.

Order: T1 before T2 so the Canvas test consumes the exact production matrix rather than a second artifact. Each task, test first. T1 carries qrcode and the eight release surfaces so its runtime commit bumps the version; T2 bumps the patch again for the Canvas package/lock change in the same commit. Forecast: about 850 written lines (T1 450, T2 400), above the indicative 400 because output/failure matrices, independent RGBA decoding and release evidence must all execute.

## Exploration

- `presentation/cli.py` has one shared pairing-output function for `mag pair` and `mag server --pair`; current copy says no QR encoder exists.
- `infrastructure/agent_server/emparejamiento.py` owns the one-time 32-character, 300-second loopback link and contains stale no-QR statements; route/cookie semantics are not reopened.
- `tests/multiagentg/test_emparejamiento.py` already covers parser, expiry, single use, loopback refusal and live redemption; extend it rather than adding another pairing flow.
- qrcode 8.2 supplies default `ERROR_CORRECT_M`, border 4, `get_matrix` and `print_ascii`; no image factory or new Pillow dependency is used.
- `tests/fixtures/pair-qr/matrix.json` is the only matrix artifact. Canvas reads the same root file; no duplicate is committed.
- `tests/multiagentg/test_vendor_manifiesto.py` must declare the new Canvas test in `CANVAS_PROPIOS`; package/lock stay in `CANVAS_MODIFICADOS`.
- Review r1's 3 blocks and 5 important are all applied. The additional full npm audit is mandatory because the existing production audit omits devDependencies.

## How it is verified

Level 1, every delivery (each command goes in `## Commands` with its receipt):

```
touched tests: uv run --locked python -m pytest tests/multiagentg/test_pair_qr.py tests/multiagentg/test_emparejamiento.py tests/multiagentg/test_agent_server_mount.py tests/multiagentg/test_vendor_manifiesto.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
importers: uv run --locked python -m pytest tests/multiagentg/test_api_cli.py tests/multiagentg/test_b15_relevo.py tests/multiagentg/test_version_unica.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
lint: uv run --locked ruff format --check && uv run --locked ruff check
type check: uv run --locked ty check --python-platform linux && uv run --locked mag capas --check
census tests: uv run --locked python -m pytest tests/scripts/test_gate_origenes.py tests/scripts/test_release_manifest.py -o addopts="" -q --noconftest -p no:cacheprovider -n0
Canvas: cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run src/fixtures/pair-qr/pair-qr.test.ts
```

Extended level 1, when a task touches a risk zone (its `Zone` cell):

| Zone | Paths that put a task in it | Commands |
|---|---|---|
| Migration | none in this repo | none |
| Auth or security | pairing URL output, fallback and route preservation | Secret-bearing exception/sentinel matrix, always-failing stream startup/redemption, no new credential or remote surface and existing pairing security tests |
| API contract | production matrix and both CLI forms | Exact URL/matrix/UTF-8/TTY contracts, sole-fixture identity, Python producer comparison and jsQR independent decode |
| Dependencies | `pyproject.toml`, `uv.lock`, Canvas package/lock | `uv lock --check`, Python dependency audit and `cd vendor/agent-canvas && npm audit --json` without `--omit=dev`; record advisory result |
| CI workflows and the scripts they call | Canvas decoder and release fixture | Full Canvas gate, workflow/manifest/census tests, suppressions and AST duplicate-name scan |
| Cross-cutting configuration | Windows/POSIX streams and eight version sources | Platform-independent stream doubles with zero skips, version checks, Cargo metadata and installer BOM preservation |

Full suite (the CI runs it at the start of each round):

```
uv run --locked python -m pytest tests/multiagentg tests/scripts -o addopts="" -q --noconftest -p no:cacheprovider
```

The developer does not run the full suite, real third-party OAuth/provider traffic, a camera-only test or remote pairing. CI is the suite of record. Final receipts include the Python audit, full npm dev-inclusive audit and zero-skip Python/Canvas totals.

## Requirement → tests

| Requirement | Tests |
|---|---|
| R1 | Both CLI forms encode the exact issued URL, retain text/instructions, remove stale no-QR copy and preserve route/security behavior |
| R2 | Default correction, fit, four-module border, TTY/non-TTY, exact Unicode points, helper-local import/call bans and no legacy-encoding skip |
| R3 | Sole JSON fixture, exact fixed URL, Python production equality and jsQR 8×8 RGBA independent decode |
| R4 | Encoder/Unicode/one-time/always-failing streams, constant warning, no secret/log traceback, continued startup and redemption |
| R5 | Both locks/audits, notices, `CANVAS_PROPIOS`/`CANVAS_MODIFICADOS`, guide and eight version sources |
| R6 | No remote/public/new-credential surface; existing loopback refusal remains green |

## Open problems folded in

None related: `PROBLEMS.md` was checked on 2026-12-12. P-124 remains the aggregate parity tracker and is not deleted by this revision.

## Spec problems

None yet.

## Deviations accepted in the audit

None yet.

## Log

- 2026-12-12 · Independent review-r1 returned 3 blocks and 5 important; all proposals were applied and spec 038 approved under ADR-0078. r1 tasks drafted for the integrated base.
- 2026-12-22 · Round 1: audit 1 of `2470c16b` passed with eight minor findings, fixed in `e11d702e`.
- 2026-12-25 · Round 2: audit 2 returned WARNING with four findings, fixed in `39dfbce8` (release 6.2.221); the receipts are in the spec's Final validation.
