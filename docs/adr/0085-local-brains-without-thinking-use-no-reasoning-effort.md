# ADR-0085 · Local brains without thinking use no reasoning effort

- **Status:** accepted
- **Date:** 2026-12-15 · **Decides:** owner

## Context

P-103's built-Canvas cron proof cannot complete with the measured local models. The vendored agent sends a
`thinking` parameter and both `qwen2.5:0.5b` and `qwen3` answer HTTP 400 because they do not support it. The
product `/v1` chat handler forwards messages, model and tools, but not `reasoning_effort`, so the existing API
overlay cannot correct the agent path. The vendor's measured local configuration uses `reasoning_effort="none"`.

## Decision

- Default local-brain seeding sets `reasoning_effort="none"` for a seeded local model without thinking mode.
  The P-103 reference brain is Ollama `qwen3:8b`, and its real built-Canvas cron proof uses that value.
- The setting reaches the actual agent-brain routing path, not only `/v1` chat. No new public `/v1` field or
  second model provider is introduced.
- This is not a global override for explicitly configured profiles or models with thinking mode, and it does
  not authorize remote traffic, a new credential path or a different automation execution policy.
- The decision takes effect when its implementation and focused tests merge. P-103 closes only after the
  existing spec005 §8 proof creates a cron automation from the built Canvas, watches it run unattended with
  real `qwen3:8b`, preserves its history and proves the execution gate, with zero third-party requests.

## Consequences

The implementation can proceed as a bounded P-103 bug fix within spec005's still-open end-to-end requirement.
Tests must prove the seeded value reaches the agent and that explicit compatible profiles are not overwritten.
The manual real-model receipt remains distinct from automated fake-brain tests. Version-bearing surfaces change
together for runtime code, and the closing commit cites P-103.

How it is applied (2026-12-27, over specs 020, 022 and 039):

- A profile of `kind = "local"` without a declared `reasoning_effort` resolves to `none`; a declared value wins,
  and no capability is guessed from a model name. A local model that thinks keeps doing it by declaring its value.
- Measured with the real agent LLM against a loopback server, before and after: the direct agent sent `high`, the
  default of its LLM class, and now sends `none`; through `/v1` the brain received no value and now receives `none`.
- `/v1` still has no such field. `/brain/v1`, which spec 039 added with one, keeps it: what a request asks for wins
  over the brain's value for that call only.

## Alternatives discarded

- Requiring every compatible local profile to declare the value explicitly: rejected by the owner in favor of
  the measured default for seeded models without thinking.
- Keeping the current default: it leaves the measured HTTP 400 and blocks the required real automation proof.

## Sources

- Owner, 2026-12-15, selected "Usar reasoning_effort=none (Recommended)" for P-103 and the real cron proof.
- `PROBLEMS.md`, P-103's measured HTTP 400 and the remaining spec005 §8 evidence requirement.
- `docs/specs/005-automations/spec.md`, R1, and `tasks-r1.md` §6/§8.
- `vendor/openhands/workspace/agent_sandbox/TESTING.md` and `testing/agent_ollama_example.py`, measured local
  `reasoning_effort="none"` configuration.
