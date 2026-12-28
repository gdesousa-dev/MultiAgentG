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

- What a child has to confirm, by its own rules or its parent's, is asked to the user (owner,
  2026-12-27), never to the parent. With the permission mode `preguntar`, the default, an `allow`
  of the child's own definition lifts nothing its parent asks. A `deny` stays a denial.
- The question is an entry of the one tray of confirmations: it names the subagent and the whole
  of what it wants to run (every field of the action that is not at its default, in full:
  hiding a credential could hide what runs, and the question is neither stored nor logged), the canvas shows it over any screen and the terminal in its tray. An
  answer covers that action alone and is never remembered.
- After each answer the whole batch is decided again: what is denied by then does not run, and
  what has to be confirmed by then and was not approved is asked.
- The child waits inside its run: nothing of the parent is locked for the answer, and its step
  cap holds. The question is withdrawn when the parent is stopped or closed, and after five
  minutes without an answer the action is refused. A prompt sent to a child that waits is refused.
- Where nobody can answer it stays refused: a server without a port of its own (`mag run`, the
  editor protocol) and the runs of automations.
- A restriction that reaches a parent after it launched a child reaches the child too.
- Both the tools an agent declares and the list the parent's conversation was opened with narrow
  the child's. A tool that only reads (`grep`, `glob`, `webfetch`, `websearch`) is kept when that
  list has another that does the same (the shell; for the two searches, the file editor too), so
  that `explore` keeps its tools in an ordinary conversation. A child that is already open keeps
  its tools, as its parent does.
- Monthly budgets do not change: a child spends its own agent's (spec 026, R9).

## Alternatives discarded

- Refusing the child what would be asked: the user could not say yes to it.
- Ending the child's run at each question and running it again with the answer: the new run
  restarts the count of iterations, can undo a stop and lets a follow-up in between a call and
  its result.

- The child's own definition only, as before: delegating was a way around the parent's limits.
- Freezing the parent's restrictions when the child is launched: a limit set afterwards would not
  reach a child in the background.
