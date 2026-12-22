# Design · Spec 015 · Websearch as an agent tool

- **Patterns:** none; the implementation follows the existing imagegen/webfetch registration and command-gate patterns rather than introducing a new architecture.

## The problem

The route body and the agent tool have different confirmation requirements: the route may open a 409 tray, while an agent action must be asked only once by the vendored execution gate. The tool also needs the existing limiter and accounting instances, which are created only after route registration. Those choices must not be left to implementation.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Body | `infrastructure/agent_server/websearch_body.py` | Read policy, deny-only gate decision, provider/off/destination handling, rate refusal, accounting and observation-safe answers; loads without the vendor. |
| Registration | `infrastructure/agent_server/websearch_tool.py` | Query schema, executor, annotations and idempotent SDK registration only. |
| Gate mapping | `infrastructure/agent_server/gate_ejecucion.py` | Map the agent action to `("websearch.use", query)` so allow/deny rules have the published identity. |
| Mount | `infrastructure/agent_server/agent_server.py` | Install before tool tolerance; inject `app.state.uso_v1` and `app.state.limite_investigar` after routes create them. |
| Tests | `tests/multiagentg/test_websearch_tool.py` | Body behavior plus a vendor subprocess probe. |
| Release | `pyproject.toml`, `uv.lock`, `installer/install-mag-online.iss`, `desktop-tauri/Cargo.toml`, `desktop-tauri/Cargo.lock`, `desktop-tauri/tauri.conf.json`, `.github/ISSUE_TEMPLATE/bug-report.yml`, `tests/scripts/test_release_manifest.py` | Bump the one product version in every current source and regenerate the lock in the same runtime change; all eight version literals remain consistent. |

The body calls the existing `web/search.py` and provider pipeline. It catches the rate limiter's `HTTPException` explicitly; a generic `ValueError` handler would miss it. Annotations use `readOnlyHint=False`, `destructiveHint=False`, `idempotentHint=False` and `openWorldHint=True`, matching the route's existing non-read-only decision and external destination.

Successful answers serialize `{**answer.payload(), "contado": answer.counted}` with `json.dumps(..., ensure_ascii=False, sort_keys=True)`; `SearchAnswer.payload()` itself remains unchanged. A limiter `HTTPException` becomes an error observation whose text is `f"{exc.detail}\nRetry-After: {exc.headers['Retry-After']}"`. Tests parse `contado` for both wired and unwired accounting and assert `is_error`, the existing 429 detail, and the exact `Retry-After` value.

## Design decisions

- Keep the name `websearch` and permission identity `websearch.use`; do not create aliases.
- The body implements only the DENY half. CONFIRMAR belongs to `Agent._requires_user_confirmation` and is never duplicated.
- Inject the one limiter and one accounting instance at mount; module-level replacements are forbidden.
- Follow imagegen registration: enabled registers, disabled does not, and repeated installation is a no-op. The policy is still read per call. Installation emits no new warning; the existing tolerance warns only when a profile or conversation names an unavailable tool.
- No real provider traffic in tests: provider clients are faked at the existing registry boundary.
