# Spec 015 · Websearch as an agent tool

- **Status:** in progress
- **Approval:** owner, 2026-12-05 ("Approve spec 015 (Recommended)")
- **Topic:** Expose the existing web-search policy and provider pipeline as a real agent tool, without rebuilding the HTTP route.
- **Ticket:** N-22 / B-41 / row 28
- **Decisions:** Uses [ADR-0002](../../adr/0002-loopback-by-default-and-authentication-always-on.md), [ADR-0007](../../adr/0007-no-telemetry.md), [ADR-0037](../../adr/0037-agent-surfaces-go-through-the-gate.md) and [ADR-0074](../../adr/0074-a-tool-the-server-does-not-register-degrades-explicitly.md). Creates none.
- **Design:** `design.md` covers registration, one-gate semantics, limiter/accounting handoffs and secret boundaries.
- **Depends on:** `fix/sesion-reinicio-pc` merged first so the current CI fixes and version are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-04 | The agent-registered websearch tool, its policy/gate/rate/accounting wiring and focused tests | `tasks-r1.md` | not opened |

## Why

The only live HTTP search path is the legacy `POST /api/investigar` (`mag_api.py:1697-1719`). The policy-aware `websearch_route.buscar` has no production caller, and no `websearch` tool exists in the agent registry. The deep audit requires provider selection, rate limits, disable and per-query cost, not a second HTTP endpoint.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | The vendored registry exposes a tool named `websearch` with one required string `query` operand and no second registry or resolver. The body trims `query`; an empty or whitespace-only value returns `consulta vacía` as an error observation before policy, gate, provider, limiter or accounting and consumes no rate window. | A vendor subprocess resolves the tool by name and checks its schema in `tests/multiagentg/test_websearch_tool.py`. Body tests cover empty and whitespace-only queries and prove no confirmation, limiter mark, provider request or accounting write. |
| R2 | r1 | Each call applies the existing two-layer `websearch` policy, including enabled/provider/max_per_minute/cost_per_query, and uses the existing closed provider and destination rules. | Body tests cover state/project precedence, disabled, unknown provider, blocked destination and no credential in output. |
| R3 | r1 | A denied query is refused before any provider request; a confirmation is requested only by the vendored execution gate and an allow rule for `websearch.use` can dispense it, with no second tray. | Focused gate tests prove deny in every mode, one ask, allow and no duplicate confirmation. |
| R4 | r1 | Calls share `app.state.limite_investigar`; over-rate calls return an error observation with the existing Retry-After information and perform no request or accounting write. | A body test proves the mounted limiter is used and a 429 becomes an error observation. |
| R5 | r1 | Answered calls are counted once in the existing `app.state.uso_v1` with provider and declared cost; an unwired mount reports uncounted instead of creating another accumulator. | A mounted probe proves identity with `app.state.uso_v1` and body tests read back counted and uncounted outcomes. |
| R6 | r1 | Registration is idempotent and follows the enabled policy at startup: enabled registers, and disabled leaves the name unregistered. Installation itself emits no new warning; when a saved profile or conversation names the unregistered tool, the existing tolerance emits its documented warning and excludes it. A per-call disabled state returns an error observation. | Each startup state runs in a fresh vendor subprocess, and `install()` is called twice within each probe. The disabled probe resolves a profile that names `websearch` and captures exactly one existing tolerance warning; a separate body test enables registration first and then disables the per-call policy. |
| R7 | r1 | Provider keys are read only through `key_of(provider)` from the provider's existing environment `secret_name`. The action schema contains only `query`; the implementation never writes preferences or logs provider keys, and it redacts a non-empty provider key from any provider exception before returning an observation. | Tests use a sentinel key for both a successful and a failing fake provider, inspect action arguments, observation text and captured logs, and assert that no preference file is created or modified. |
| R8 | r1 | The change leaves the `/api/investigar` handler, its request/response schema and its Tavily client unchanged and adds no provider or second confirmation flow. Because R4 mandates the existing shared limiter, agent calls consume the same window as `/api/investigar`, and applying `max_per_minute` changes that shared limiter's ceiling; these shared-rate effects are intentional. Runtime changes bump every product-version source together. | `git diff --exit-code origin/main...HEAD -- src/multiagentg/infrastructure/agent_server/mag_api.py` exits 0, the existing `/api/investigar` tests in `test_web_investigar.py` and `test_limite_frecuencia.py` pass unchanged, version-consistency tests pass, and `uv lock --check` exits 0. |

## Problems this spec closes

None: `PROBLEMS.md` was reviewed on 2026-12-04. P-124 is the aggregate parity tracker and cannot be closed by this single entry; no other open entry names this scope.

## Out of scope

- Rebuilding or rerouting the HTTP search endpoint.
- Adding Exa, Firecrawl, Parallel, Tinyfish or hosted provider clients.
- New telemetry, a second limiter, a second accounting accumulator or a second confirmation tray.
- Real provider calls in automated tests.

## Final validation

Pending.
