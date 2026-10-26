# ADR-0065 · `tooling/` stays outside the four layers

- **Status:** in force
- **Date:** 2026-10-26 · **Decides:** owner

## Context

Spec 006 r2 wrote the architecture profile (`.claude/architecture.json`) as a literal
translation of `docs/architecture/layers.md` §1: one zone for `src/multiagentg` with the
four layers the document declares, because the owner fixed four layers (2026-10-25, review
I-18: "Solo layers"). Run over the 147 files of the zone, `check.py --all` reports two
`location` findings, both medium: `src/multiagentg/tooling/__init__.py:0` and
`src/multiagentg/tooling/layers.py:0`, "folder outside the declared layers". Row PC-01 of
`docs/architecture/plan-vs-code.md` carried the question for the owner.

## Decision

`src/multiagentg/tooling/` sits outside the four layers, as the document's own §3
("Outside the layers (and why)") already says (`docs/architecture/layers.md:136`): the layer
map that `mag capas` draws is a development tool, it may import everything and only
`presentation` imports it (R3). The document is updated to state this for `tooling` in its
own section (§8). The profile keeps the four layers: no fifth layer is declared and no
`exclude` is added, so the two `location` findings stay recorded in the report as accepted
deviations rather than silenced in code.

## Consequences

`check.py` keeps reporting the two `location` findings on every review run; they are read as
the profile's fixed content meeting the document's §3, not as a regression. `mag capas
--check` is unaffected: R1–R6 stay green, because `tooling` is declared tooling in the
checker's own terms and R3 is what rules it. Spec 006 r3 does not touch this row.

## Alternatives discarded

The row's recommendation offered narrowing the profile, either with
`exclude: ["tooling/**"]` or by declaring a fifth layer. Both are discarded: the first
silences a rule the document states, and the second changes an architecture the owner fixed
as four layers.

## Sources

- `docs/architecture/plan-vs-code.md`, row PC-01 (`src/multiagentg/tooling/`).
- `docs/architecture/layers.md:136` and the §8 section this decision added.
- `.claude/architecture.json` (one zone, four layers, `patterns: ["layers"]`).
- `docs/architecture/reports/2026-10-26-all.md` (the two `location` findings over 147 files).
- Owner's decision of 2026-10-26 (spec 006 r2, task T3).
