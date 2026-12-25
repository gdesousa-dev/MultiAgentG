# ADR-0066 · The installer ships one channel, the Windows setup, unsigned

- **Status:** in force
- **Date:** 2026-10-26 · **Decides:** owner

## Context

Spec 001's plan, migrated unchanged into `docs/specs/001-orchestration/spec.md`
(lines 298-303 and 311), promises native channels for four platforms (pipx, winget, Homebrew,
AppImage/deb/rpm) and records slice 5 "Instalador firmado multiplataforma" as done on
2026-09-17. The tree ships a single unsigned Windows Inno setup
(`installer/install-mag-online.iss`, `installer/third_party.toml`) and a PowerShell
installer (`scripts/install-mag.ps1`, `scripts/build-setup.ps1`); there is no winget
manifest, no Homebrew tap and no Linux packaging. `docs/audits/HARDENING.md:23` (P-029)
records that the setup is unsigned. The drift is row PC-04 of
`docs/architecture/plan-vs-code.md`.

## Decision

What the code ships is what is true: one channel, the Windows setup, and unsigned. The plan
of spec 001 is a migrated historical body and is not rewritten (spec 006 R1 keeps migrated
bodies unchanged). This ADR records the decision, and the report keeps the row.

Amended 2026-12-22 (owner approval in session, parity rule: only paid-service features stay out): the
Windows setup stays the current channel, and the Linux and macOS channels (AppImage/deb/rpm, Homebrew
tap, pipx/winget manifests) are built unsigned; Authenticode signing stays out until a certificate is
bought (paid).

## Consequences

The plan's channel table and slice 5 stay as written and are read as the state of
2026-09-17, not as a promise of what the repo ships; a reader who needs today's truth finds
it here and in the report's row. No code and no plan is edited for this row, and the
multi-platform channels are not built in this spec.

## Alternatives discarded

Not recorded.

## Sources

- `docs/architecture/plan-vs-code.md`, row PC-04.
- `docs/specs/001-orchestration/spec.md:298-303` and `:311` (migrated body, read at
  `4247b06d` as `docs/plans/PLAN-ORQUESTACION.md:275-287` and `:311`).
- `ls installer` → `install-mag-online.iss`, `third_party.toml`.
- `docs/audits/HARDENING.md:23` (P-029: the setup is unsigned).
- Owner's decision of 2026-10-26 (spec 006 r2, task T3).
