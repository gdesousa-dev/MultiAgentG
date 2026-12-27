# ADR-0087 · A subagent never does more than whoever launched it

- **Status:** in force
- **Date:** 2026-12-27 · **Decides:** owner

## Context

Specs 025 and 026 decided each action of a subagent with the child's own definition only. A parent
that was denied an edit, confirmed every command or had fewer tools could hand the work to a child
and have it done.

## Decision

A subagent also obeys the restrictions of whoever launches it, along the whole chain, and the
strictest one wins: deny, then ask, then allow.

- Each action is decided with the child's definition and with what governs every conversation above
  it, each apart, so no `allow` lifts another one's `deny` or `ask`.
- The execution (`plan` over `build`), the permission mode, the confirmation policy of the parent's
  conversation and the step cap are the strictest of the chain.
- A child is built with no tool that an agent above it leaves out of its declared `tools`.
- The chain is what this server recorded when it opened the child, never what a client or a stored
  file says. What governs each link is read again on every decision.

## Consequences

- What a parent would have to confirm is refused to its child, which has nobody to confirm with.
  With the permission mode `preguntar`, the default, a child does only what its parent would do
  without asking: an `allow` of the child's own definition, those of `explore` included, lifts
  nothing. To give a child more, the user allows it to the parent too.
- A restriction that reaches a parent after it launched a child reaches the child too.
- Both the tools an agent declares and the list the parent's conversation was opened with narrow
  the child's. A tool that only reads (`grep`, `glob`, `webfetch`, `websearch`) is kept when that
  list has another that does the same (the shell; for the two searches, the file editor too), so
  that `explore` keeps its tools in an ordinary conversation. A child that is already open keeps
  its tools, as its parent does.
- Monthly budgets do not change: a child spends its own agent's (spec 026, R9).

## Alternatives discarded

- The child's own definition only, as before: delegating was a way around the parent's limits.
- Freezing the parent's restrictions when the child is launched: a limit set afterwards would not
  reach a child in the background.
