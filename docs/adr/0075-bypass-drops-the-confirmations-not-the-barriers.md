# ADR-0075 · bypass drops the confirmations, not the barriers

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

ADR-0041 decided that `bypass` still asks nothing, not even for the git forms that run
code. The owner rejected it on 2026-11-07
(`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0041):
`bypass` means running the operations the policy allows without interactive confirmations,
while the structural barriers stay. A mode that asks nothing makes the question the only
barrier; once the question is gone, what is left has to be the rule, not the absence of
one. The structural alternatives the agents had already proposed are in ADR-0041's
discarded section (`deny` by default for those forms in the structural guard, plus
`edit */.git/config deny` and `edit */.git/hooks/* deny`), and the layers it leans on are
the ones ADR-0028, ADR-0040, ADR-0042 and ADR-0044 decide.

## Decision

`bypass` is the mode in which the operations the policy allows run without an interactive
confirmation: the gate resolves them and records each one. It does not switch the guard
off, and it changes nothing the policy denies. Blocked or controlled in `bypass`, in every
case:

- access to secrets and to the session token (the paths of P-075 and P-092);
- escape from the workspace (paths outside the allowed roots);
- dangerous edits to `.git/config` and `.git/hooks/*`;
- git able to run external code: `core.fsmonitor`, hooks, `diff.external`, `textconv`,
  `protocol.ext` and `core.gitProxy` (ADR-0044, P-096);
- the commands denied in every mode (ADR-0028);
- editing the execution gate itself and disabling its limits;
- running outside the sandbox when the sandbox is mandatory;
- unauthorized network, privilege escalation and disabling the safe git config (P-090).

So what `bypass` changes is the prompt, not the rule: what the policy allows runs
immediately, with its audit record, and an irreversible action is still authorized before
it runs (the condition of ADR-0037).

## Consequences

ADR-0041 is left `superseded` for traceability. `bypass` stops being the mode where
`git config`, the hooks and the filters are ask-free, and the git hardening that closes
that door structurally (P-090, P-096) belongs to spec 010 r1, whose ADRs are this one,
ADR-0042 and ADR-0044. The tray of pending confirmations (P-044, spec 008 r1) is
unaffected: `bypass` waives it only for what the policy allows.

## Alternatives discarded

- `bypass` asking nothing at all (ADR-0041): the owner rejected it on 2026-11-07.
- One mode per subsystem: one single source of truth per capability, so the gate keeps a
  single decision point and the mode only decides whether it asks.
- `deny` by default for the git forms that run code: an option for spec 010 r1, not a reason
  to keep the question as the only barrier.

## Sources

- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0041.
- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md:12-25` (criterion 2).
- `docs/adr/0041-bypass-mode-asks-nothing.md`: the ADR this one replaces.
- `docs/adr/0028-execution-gate-default-rules.md`,
  `docs/adr/0040-default-git-rule-allows-read-only-commands.md`,
  `docs/adr/0042-find-delete-tar-chmod-and-git-filters.md`,
  `docs/adr/0044-git-launched-by-mag-and-the-vendor-runs-no-repo-config.md` and
  `docs/adr/0037-agent-surfaces-go-through-the-gate.md`.
- `PROBLEMS.md`, rows P-075, P-090, P-092 and P-096.
- `docs/specs/010-git-hardening/spec.md` and `docs/specs/008-gate-surfaces/spec.md`.
