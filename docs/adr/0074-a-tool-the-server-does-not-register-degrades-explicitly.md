# ADR-0074 · A tool the server does not register degrades explicitly

- **Status:** accepted
- **Date:** 2026-11-07 · **Decides:** owner

## Context

ADR-0036 decided that a tool the server does not register is ignored with a warning in
the log, so that profiles saved with the browser keep working. The owner rejected that on
2026-11-07 (`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row
0036): a degradation that only reaches the log is not explicit, and a function that cannot
run is not presented as available. The case is real: the product retired the agent's
browser (P-028) and the profiles and conversations saved before that still name
`browser_tool_set`; the conversations API does not validate tool names at creation, and the
agent only fails when it resolves its tools, with `KeyError "ToolDefinition
'browser_tool_set' is not registered"`
(`vendor/openhands/sdk/tool/registry.py:160`; mag's wrapper,
`src/multiagentg/infrastructure/agent_server/herramientas.py:1-26`).

The registry already carries what is needed, so this ADR reuses it instead of building a
parallel one: `register_tool` (`vendor/openhands/sdk/tool/registry.py:113`),
`resolve_tool` (`:149`), `is_tool_usable` (`:180`), `list_usable_tools` (`:193`) and
`ToolDefinition.is_usable()` per tool (`vendor/openhands/sdk/tool/tool.py:409-412`).

## Decision

Every tool a profile names gets one capability status, computed from that same
registration and usability system, and the status is what the interface and the model see:

- **available** — registered and usable in this environment: it is resolved and offered to
  the model.
- **adapted** — an adapter maps the named tool onto a current one, with the
  transformation recorded (the rule of P-085: detect the reference, identify the
  capability, map it to the current tool, apply the permissions, record the change and
  detect incompatibilities after updates; no blind text replacement): it is offered under
  the mapped tool and the mapping is visible.
- **restricted** — registered and usable with reduced parameters (the example is
  `terminal` with `shell_path` fixed,
  `src/multiagentg/infrastructure/agent_server/herramientas.py:71-84`): it is offered with
  the restriction stated.
- **incompatible** — not registered, not usable here, or with no safe equivalence: the
  profile still loads, the tool is not offered to the model, the interface shows why, a
  task that depends on it cannot fake success, and the rest of the profile keeps working.

An unknown name is never answered with a 422, and an adapter is tried before declaring
incompatibility: the owner's order for a third-party capability is keep · encapsulate ·
adapt · isolate · rebuild · quarantine, with quarantine only as a last resort
(`docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md:12-25`).
`GET /api/conversations/{id}` keeps showing what was asked for and adds what actually runs.

## Consequences

ADR-0036 is left `superseded` for traceability and its log-only behaviour is replaced by
the classification and its visibility: the tolerance hook of
`src/multiagentg/infrastructure/agent_server/herramientas.py:52-68` keeps loading the
profile and stops treating "not registered" as silence. Spec 008 r1 carries the surfaces
the gate and the tray of pending confirmations need.

## Alternatives discarded

- Answering 422 for an unknown name: it leaves the profiles and conversations saved with
  the browser unusable, and the interface gives no way to fix them.
- The log-only warning of ADR-0036: the owner rejected it on 2026-11-07.
- Deleting the tool from the saved profiles: it removes a useful capability, which is never
  the first answer to a compatibility problem.

## Sources

- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md`, Part 1, row 0036.
- `docs/specs/006-workflow-adoption/OWNER-DECISIONS-2026-11-07.md:12-25` (criteria 2, 3,
  5, 8 and 10) and Part 2, row P-085.
- `vendor/openhands/sdk/tool/registry.py:113`, `:149`, `:160`, `:180` and `:193`.
- `vendor/openhands/sdk/tool/tool.py:409-412`.
- `src/multiagentg/infrastructure/agent_server/herramientas.py:1-26`, `:52-68` and
  `:71-84`.
- `docs/adr/0036-unregistered-tools-ignored-with-a-warning.md`: the ADR this one replaces.
