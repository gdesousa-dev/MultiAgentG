# ADR-0071 · Presentation's bridges to infrastructure are accepted

- **Status:** in force
- **Date:** 2026-10-26 · **Decides:** owner

## Context

The layers sheet's judgment (question Q3, "a layer is skipped") found that `presentation`
reaches `infrastructure` directly: `src/multiagentg/presentation/cli.py` imports
`multiagentg.infrastructure` in 32 lines (`:15`, `:16`, `:440`, `:513`, `:521`, `:554`,
`:564`, `:569`, `:713`, `:724`, `:757`, `:762`, `:765`, `:863`, `:864`, `:870`, `:994`,
`:1082-1085`, `:1199-1201`, `:1241`, `:1252`, `:1253`, `:1256`, `:1275`, `:1298`, `:1323`,
`:1352`) and makes two direct store-adapter calls: `:923-935` builds `SaludSqlite(db)` and
calls `purgar_expirados()`, where `src/multiagentg/application/ladder/health.py:177`
(`purge_expired`) does the pure part behind the port, and `:569` builds `SqliteStore`
directly, where the `CodeStore` port is the declared contract
(`docs/architecture/layers.md:62-66`). The document's own map already declares the imports
(`:108`, presentation "Imports from: application, infrastructure, tooling") and the
composition root (`:167`). Row PC-11 of `docs/architecture/plan-vs-code.md`.

## Decision

The 32 import lines and the 2 direct store-adapter calls are accepted as they are. The
layers document is updated to name them as the accepted bridges of `presentation` (§8), so
the map, the note and the report agree.

## Consequences

The judgment row closes as accepted, with its evidence in the document and in the report; no
code changes. The two calls stay where they are: the CLI is the composition root and the
direct store wiring is its job, and the pure part of the purge remains in `application`
(`health.py:177`) behind the port, as before.

## Alternatives discarded

The row's alternative was to route the two calls through `purge_expired` and `CodeStore`
(fix the code). It is discarded for now: the deviation is small, declared and green in the
mechanical rules, and the layer rule it touches is about direction, not about who assembles.

## Sources

- `docs/architecture/plan-vs-code.md`, row PC-11.
- `docs/architecture/reports/2026-10-26-all.md`, judgment Q3 of the `layers` sheet.
- `docs/architecture/layers.md:108`, `:167` and `:62-66`, plus the §8 section this decision
  added.
- `src/multiagentg/presentation/cli.py:569` and `:923-935`.
- `src/multiagentg/application/ladder/health.py:177` (`purge_expired`).
- Owner's decision of 2026-10-26 (spec 006 r2, task T3).
