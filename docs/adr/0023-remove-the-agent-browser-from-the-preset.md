# ADR-0023 · Remove the agent's browser from the preset (P-028)

- **Status:** in force
- **Date:** 2026-09-30 · **Decides:** owner

## Context

One of the owner's decisions of the cloud session of 2026-09-30. Problem P-028: the agent's browser.

## Decision

The agent's browser is removed from the preset instead of installing `browser-use`.

Amended 2026-12-22 (owner approval in session, parity rule: only paid-service features stay out): the agent's browser stays in the preset as a locally built tool, the browser namespace over the local runtime; if its runtime is missing it degrades explicitly ([ADR-0074](0074-a-tool-the-server-does-not-register-degrades-explicitly.md)), and `browser-use` is still not installed.

## Consequences

Web search continues with Tavily.

## Alternatives discarded

Installing `browser-use`; the source gives no reason.

## Sources

- `MEMORIA.md:71` at the base commit `4247b06d`. (section heading with the date)
- `MEMORIA.md:78-79` at the base commit `4247b06d`.
