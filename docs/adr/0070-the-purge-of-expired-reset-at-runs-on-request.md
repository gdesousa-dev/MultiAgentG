# ADR-0070 · The purge of expired `reset_at` runs on request, the recovery at read time

- **Status:** in force
- **Date:** 2026-10-26 · **Decides:** owner

## Context

Spec 001 §6.2 says the expired `reset_at` are purged at start-up ("Al arrancar se purgan los
`reset_at` vencidos. Eso es lo que hace que salte solo y vuelva solo sin intervención.",
migrated to `docs/specs/001-orchestration/spec.md:227-228`). The persisted purge runs only
with a flag: `--purge-expired` is declared at `src/multiagentg/presentation/cli.py:207-211`
and its only call is at `:923-935` (`SaludSqlite(db).purgar_expirados()`, the adapter at
`src/multiagentg/infrastructure/store/salud_sqlite.py:105-124`). The expiry is honoured at
read time instead: `src/multiagentg/application/ladder/health.py:46-57` (`is_available`
returns True once `reset_at` has passed) and
`src/multiagentg/infrastructure/store/salud_sqlite.py:92-100` (`fallos_activos` filters at
read), which is what makes the automatic recovery work. Row PC-10 of
`docs/architecture/plan-vs-code.md`.

## Decision

The code's behavior is what the document says and what is true: the persisted purge runs
only with `mag health --purge-expired` and the recovery works at read time. The plan body is
migrated and not rewritten (spec 006 R1 keeps migrated bodies unchanged), so this ADR and
the report row are the record of the decision.

## Consequences

No start-up purge is added and no plan line is edited: the sentence of §6.2 is read as the
2026-09 plan's wording, and this ADR states the behavior of today. The other check this
revision received, §6.5 ("no hop after executed tool calls"), was verified green and has no
row; it is recorded in the report's §7 note so the check's result is not lost.

## Alternatives discarded

The row offered "both": adding the automatic start-up purge the sentence promises. It is
discarded; the owner took the code's behavior as the true one.

## Sources

- `docs/architecture/plan-vs-code.md`, row PC-10.
- `docs/specs/001-orchestration/spec.md:227-228`.
- `src/multiagentg/presentation/cli.py:207-211` and `:923-935`.
- `src/multiagentg/infrastructure/store/salud_sqlite.py:92-100` and `:105-124`.
- `src/multiagentg/application/ladder/health.py:46-57`.
- Owner's decision of 2026-10-26 (spec 006 r2, task T3).
