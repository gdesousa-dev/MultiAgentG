# Spec 011 · Canvas hygiene

- **Status:** draft
- **Approval:** pending (queued in spec 006's Steps index, step 12; needs the owner's approval before work)
- **Topic:** the canvas bundles only the skills the owner keeps, none of them names the retired browser tool, and its own lint and format checks pass in a gate.
- **Ticket:** —
- **Decisions:** [ADR-0022](../../adr/0022-disable-remote-public-skills.md), [ADR-0023](../../adr/0023-remove-the-agent-browser-from-the-preset.md), [ADR-0027](../../adr/0027-original-canvas-lock-verified-by-hash.md), [ADR-0050](../../adr/0050-canvas-as-the-sixth-ci-gate.md); creates none
- **Design:** none
- **Depends on:** the owner's decisions of step 3 of spec 006's Steps index

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | — | P-050 (~60 public skills bundled in the canvas), P-085 (bundled skills name the retired browser tool), P-087 (the canvas's `eslint` and `prettier` fail and no gate runs them) | `tasks-r1.md` | not opened |

## Why

- **The canvas bundles ~60 public skills (P-050).** `vendor/agent-canvas/package.json` depends on the npm extensions package (0.22.1); `src/api/agent-server-adapter.ts:797` (`buildBundledSkills`) and `:850-871` put them into `agent_context.skills`; `src/api/skills-service.ts:37` (`PUBLIC_SKILLS`). There is no download at run time (an npm snapshot pinned by the original lock), but they are third-party skills that can run shell; only those enabled or invoked by name get in. It clashes with "only local skills" if that is read strictly.
- **Bundled skills name the retired browser tool (P-085).** The skill files of the npm extensions package (`agent-creator/SKILL.md`, `agent-creator/references/fallback.md`, `agent-canvas-environment/SKILL.md`, `skills/index.js`) mention `browser_tool_set`, and `index.js` ends up in the build.
- **The canvas's own lint and format fail, ungated (P-087).** `mag-preferences.tsx` and `mag-brains.tsx` already failed `prettier --check` and `eslint` before the changes of 2026-09-30 (125 eslint errors, almost all `i18next/no-literal-string`).

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | P-050: as the owner decides at step 3, the public skills are kept (pinned by version and hash in the lock) or removed from `buildBundledSkills` and `PUBLIC_SKILLS`. | a conversation created from the canvas without public skills, or the decision documented. |
| R2 | r1 | P-085: decided with R1, that catalogue is not offered or the entries that name the browser are filtered out. | `grep -rl browser_tool_set vendor/agent-canvas/build` finds nothing after the build. |
| R3 | r1 | P-087: as the owner decides at step 3, the canvas's own texts go through i18n or the `mag-*` files are exempted; then `eslint` and `prettier` are added to the canvas job (P-046). | `npx eslint src/routes` and `npx prettier --check src/routes` green. |

## Out of scope

- The canvas lock's update rules ([ADR-0027](../../adr/0027-original-canvas-lock-verified-by-hash.md), [ADR-0054](../../adr/0054-no-dependabot-ci-audits-dependencies.md)).
- The canvas's visible brand texts ([ADR-0017](../../adr/0017-canvas-brand-changes-visible-texts-only.md)).

## Final validation

Pending.
