# Spec 014 · English identifiers

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 15; needs the owner's approval before work)
- **Topic:** the repo's code identifiers, modules, tests and functions, written in Spanish, are renamed to English.
- **Ticket:** —
- **Decisions:** Creates none
- **Design:** none
- **Depends on:** spec 013 r1 (step 13) and specs 002 r2 and 003 r2 (step 14) of spec 006's Steps index; it runs last

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | the owner's request of 2026-10-25 to rename the code identifiers to English (inventory item 46) | `tasks-r1.md` | not opened |

## Why

On 2026-10-25 the owner asked for the code identifiers to be renamed to English. Spec 006 left it out of its scope as a spec of its own (owner's decision "Fuera, spec aparte", spec 006 "Decisions of the owner" and "Out of scope"), and the Language rule of `CLAUDE.md` keeps the existing Spanish identifiers until a spec of their own renames them. Examples today: `endurecer` (`src/multiagentg/infrastructure/git_seguro.py:316`), `rastreados` (`scripts/gate_origenes.py:55`), `RETENCION_S` (`tests/multiagentg/plazos.py:28`).

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | The repo's code identifiers, modules, tests and functions are in English. | the repo's gates (spec 006 R8) green after every rename commit; the check that lists the identifiers left in Spanish is fixed when this spec is approved. |

## Out of scope

- `vendor/` and `LICENSES/`.
- The two-line third-party header of the modified `src/` files and the test that requires it (owner's decision "Dejarla en español", spec 006).

## Final validation

Pending.
