# ADR-0079 · Build the optional parity scope

- **Status:** in force
- **Date:** 2026-12-05 · **Decides:** owner

## Context

Seven rows of the deep parity audit were excluded, marked N/A, left as optional low-value work or
blocked on explicit product and security decisions. The owner decided each scope on 2026-12-05. All
seven now require implementation and tests; none may remain an exclusion or an optional low-value
row.

## Decision

- **B-43 — Build endpoint:** build the structured-decision endpoint.
- **B-19 — Build managed layer:** build the system/managed configuration layer.
- **B-23 — Allow scoped opt-in:** build heap and CPU diagnostics only as a scoped opt-in, with
  redaction and refusal while secrets are resident. This is not an unrestricted memory dump.
- **J-7 — Build profile set:** build the `build`, `plan`, `general` and `explore` profiles plus the
  hidden `compaction`, `title` and `summary` profiles.
- **K-10 — Build storage API:** build `ctx.storage` and the documented V1→V2 plugin migration.
- **D-1 — Build per-user daemon:** build the per-user daemon and its lifecycle diagnostics and
  controls (`status`/`restart`/`stop`/`start`).
- **N-22 — Add all providers:** add Exa, Firecrawl, Parallel, Tinyfish and hosted beside Tavily. The
  additional providers require a separate spec so approved spec 015's Tavily tool r1 is not
  rewritten.

Every verdict above requires implementation and tests.

## Consequences

Each of the seven scopes needs its own approved spec, implementation and tests before the goal can
be called complete. There is no silent scope reduction: none can be returned to an exclusion, N/A or
an optional row. For N-22, spec 015 retains its approved Tavily tool r1 and a separate spec covers
the additional providers.

ADR-0046's blanket non-dumpable policy is superseded. Its historical decision remains on record,
but the only diagnostics exception authorized here is B-23's scoped opt-in, redacted and refused
while secrets are resident. Unrestricted memory dumps remain prohibited.

## Alternatives discarded

- Excluding any of the seven rows, declaring it N/A or leaving it as optional low-value work: the
  owner instead required every scope to be built and tested.
- Unrestricted memory dumps for B-23: the owner authorized only scoped opt-in diagnostics with
  redaction and refusal while secrets are resident.

## Sources

- Owner, 2026-12-05, literal answers: "Build endpoint" (B-43), "Build managed layer" (B-19),
  "Allow scoped opt-in" (B-23), "Build profile set" (J-7), "Build storage API" (K-10),
  "Build per-user daemon" (D-1) and "Add all providers" (N-22).
- Owner's N-22 scope decision of 2026-12-05: Exa, Firecrawl, Parallel, Tinyfish and hosted are added
  beside Tavily through a separate spec, without rewriting approved spec 015's Tavily tool r1.
- `docs/architecture/reports/2026-11-12-parity-audit-deep.md`, rows D-1 (`:117`), J-7 (`:212`), K-10
  (`:228`), N-22 (`:272`), B-19 (`:338`), B-23 (`:349`) and B-43 (`:406`).
- [ADR-0046](0046-mag-server-is-not-dumpable.md): the historical blanket non-dumpable policy and the
  sensitive-memory protection to which B-23 is the only scoped exception.
