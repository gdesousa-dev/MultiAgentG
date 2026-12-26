# Design · Spec 022 · Local System One structured decisions

- **Patterns:** none; the implementation adds a thin authenticated route and provider adapter using existing HTTP and accounting patterns.

## The problem

System One is not chat completion. Its state, structured instructions/criteria and typed answers must pass through unchanged. Authentication must precede FastAPI body validation, upstream failures must not leak bodies or keys, and usage must enter the one existing ledger without renaming or inventing token totals.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| Domain schema | `src/multiagentg/domain/systemone.py` | Typed request/response views, the three question/answer families and structural correspondence without HTTP imports or value coercion. |
| TypeSafe adapter | `src/multiagentg/infrastructure/systemone.py` | Environment key, fixed URL, wall-deadline no-proxy HTTP transport, incremental body cap, safe errors and original parsed JSON handoff. |
| Route | `src/multiagentg/infrastructure/agent_server/systemone_route.py` | Register the handler, use `_require_bearer`, invoke adapter, validate success and count the existing ledger. |
| Mount | `src/multiagentg/infrastructure/agent_server/agent_server.py` | Register once at the end of `_register_brain_v1_routes`, after `uso_v1`/`_require_bearer` exist and before the `propias` snapshot. |
| Tests | `tests/multiagentg/test_systemone.py`, `tests/multiagentg/test_systemone_route.py` | Schema, fake-transport, route/error, pass-through and accounting matrices. |
| Guide | `docs/guides/systemone.md` | Local route, model/state/questions examples, environment key and exact error semantics. |
| Release | Eight existing version-bearing files | Next free patch, synchronized versions and regenerated `uv.lock`. |

The effective request order is existing 32 MiB body cap (413), `_AuthAntesDelCuerpo` loopback/credential checks (401/403), schema validation (422), then the adapter. `_require_bearer` delegates to `_check_bearer_or_401`; do not substitute `autenticar_peticion` or add the vendor x-session fallback. Accepted and scoped credentials are exactly those of `/v1/chat/completions`.

Validation uses typed views over original parsed JSON values. It never serializes a typed model back into the request or response. Decoded JSON-value equality is the contract, not original bytes/order/whitespace. Unknown object members survive, except top-level `assets` and unsupported question types; none can change URL, credential, transport, proxy, deadline or price.

The request matrix is exact: model contains non-whitespace and is not trimmed; state is string/object/array; questions is nonempty. Instructions are optional for all types and accept string/object/array/null. Noul requires only type and allows null/{}/one-sided criteria with optional true/false members. Choice requires 1–255 criteria entries. Score requires 1–10 non-null entries. Score null is refused even where Choice/Noul null is valid.

The adapter uses existing HTTP client conventions with `trust_env=False`, fixed TypeSafe URL and redirects disabled. One monotonic 30-second wall budget covers DNS, connection, request transmission, headers and complete body read; per-operation timeouts receive only the remaining budget. Read at most 2 MiB + 1 incrementally, reject anything over 2 MiB without truncation, then decode strict UTF-8 and parse JSON. Never perform an unbounded read.

A successful 200 response has exact question-name answer keys and matching answer families. Choice names a requested criterion and its probability keys match criteria. Score legend/probabilities use string indices `0..len-1`, and legend values match criteria in order. Usage input/output tokens are integers but not booleans. Validation is structural only: no confidence, sum or weighted-score recomputation. Return the original parsed response value with unknown members retained.

## Error matrix

- Missing/blank `TYPESAFE_API_KEY`: local 500 `{"detail":"TYPESAFE_API_KEY is not configured"}` before socket creation.
- Existing local body overflow: 413; authenticated local JSON/schema failure: 422.
- Network, timeout, oversize, invalid upstream UTF-8/JSON, malformed success, redirect, non-200 2xx and unlisted status: 502 `{"detail":"TypeSafe transport or invalid response"}`.
- Upstream 400/401/402/403/422/429/500: preserve that status and return `{"detail":"TypeSafe upstream error (HTTP <status>)"}`. A 429 copies Retry-After unchanged when present.
- Raw upstream error bodies and exception strings are never returned. Fixed/interpolated details above are the only error text and secret/body sentinels are tested.

Only after complete success validation, call `app.state.uso_v1.contar` exactly once with `perfil="systemone"`, response model, `Usage(prompt_tokens=input_tokens, completion_tokens=output_tokens)` and `precio=None`; ambitos/ahora keep defaults. Total/cache/reasoning fields stay None. Construct Usage directly rather than using LiteLLM `_uso_de`, preserving a real 0/0 report. No failure receives an accounting entry.

## Design decisions

- Preserve arbitrary structured values allowed by the official per-type schemas; do not flatten them into prompt text.
- Only noul/choice/score are accepted. Box/assets/multipart are refused before upstream traffic.
- The route accepts no upstream URL, API key or price from the caller. `TYPESAFE_API_KEY` is the only credential source.
- Automated tests inject the narrow transport seam and never open a provider socket.
