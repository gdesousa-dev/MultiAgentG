# Design · Spec 039 · Local harness gateway and recipes

- **Patterns:** none; the implementation extracts the existing brain-route execution and adds protocol translators at the infrastructure boundary, without introducing a new architectural pattern.

## The problem

Three wire formats must share the existing BrainRouter without duplicating hooks, failover, accounting or budget checks. The vendor Responses route is a different product surface—an agent-conversation gateway—so route placement is a compatibility decision. The current transport is completion-buffered and has no request-scoped generation/session inputs. The design must also prevent a recipe from looking plausible while silently losing tools, images, usage, session affinity or credentials.

## How it is solved

In the File column, application/ and infrastructure/ paths are abbreviated by omitting the src/multiagentg/ prefix; tests/ and docs/ paths are repository-relative.

| Piece | File | Responsibility |
|---|---|---|
| Request options | `application/brain_routing/transport.py` | Immutable optional generation/affinity values accepted by the existing transport port; structured message content stays `object`-typed rather than being stringified; absence means legacy behavior. |
| Router propagation | `application/brain_routing/router.py` | Carry the values through profile selection and every failover attempt; no global or cross-request state. |
| HTTP/WebSocket transports | `infrastructure/brain_profiles/litellm_transport.py`, `transporte_websocket.py` | Map generation fields and LiteLLM session affinity; preserve byte-identical legacy kwargs/frames when absent. |
| Shared brain execution | `infrastructure/agent_server/brain_gateway.py` | Extract the current own `/v1` hook, profile, failover, budget, usage and safe-error pipeline once. |
| Wire translation | `infrastructure/agent_server/harness_protocols.py` | Validate local feature boundaries and LiteLLM wire types, map the bounded Anthropic subset, call the locked Responses bridge, and serialize results/errors as JSON or buffered SSE. |
| Mount | `infrastructure/agent_server/agent_server.py` | Register `/brain/v1/*` as own authenticated routes before body parsing, including model discovery with optional declared context_window; retain existing own `/v1/chat/completions`, `/v1/models` and vendor `/v1/responses`. |
| Recipes | `docs/guides/harnesses.md` | Exact Claude Code/Codex/Hermes/Pi configuration and the stock Raycast boundary. |
| Tests | `tests/multiagentg/test_harness_protocols.py`, `test_harness_routes.py`, `test_brain_request_options.py`, `test_harness_guide.py` | Pure mappings, route/security behavior, transport requests and parsed documentation snippets. |
| Release and repository records | pyproject.toml, uv.lock, the version files checked by tests/multiagentg/test_version_unica.py, docs/architecture/layers.md, docs/architecture/orchestration.md, docs/architecture/reports/2026-11-12-parity-audit-deep.md, PROBLEMS.md, HANDOFF.md | Bump runtime version and lock together; document the new routes/modules and restricted-key scope; update only C-14 gateway evidence, leaving C-14/P-124 open until the separate Raycast spec and every other audit row close; record the final SHA and validation. |

### One execution pipeline

`brain_gateway.py` owns the sequence already present in the own Chat route:

1. Authenticate through the existing own-route ASGI middleware and retain the handler's second check.
2. Validate the selected session header before loading a profile or invoking a brain.
3. Translate the protocol body into the existing message/tool model.
4. Run pre-message hooks, resolve the profile and call the router in the existing LLM thread pool.
5. Apply the same key/user/workspace budgets and account the one answered call to the same `UsoV1` instance.
6. Translate the answered `RouterResult`, actual model, provider usage, optional provider `finish_reason` and route/band headers into the requested protocol.

The existing `/v1/chat/completions` handler delegates to that pipeline. `/brain/v1/chat/completions` is an alias, not a second implementation. `/brain/v1/messages` and `/brain/v1/responses` differ only in translation. No `/v1/responses` registration is added or removed, so the vendor keeps its current conversation behavior.

### Buffered, honest streaming

The router returns a complete result. Each streaming adapter therefore completes the brain call before sending headers and then serializes a valid finite SSE sequence from that result. It never labels this as incremental provider streaming.

- Anthropic: `message_start`; one start/deltas/stop sequence per text or tool_use block; `message_delta` with final stop_reason and usage; `message_stop`. A tool input is serialized as JSON in `input_json_delta` rather than converted to text in a text block.
- Responses: `response.created`, `response.in_progress`, output item/content additions, text or function-argument deltas, done events and a terminal `response.completed` or `response.incomplete` according to the provider `finish_reason` mapping below. Sequence numbers start at zero and increase by one. Function calls remain `function_call` output items with both item id and call_id.

Upstream errors occur before SSE begins and use the protocol's normal safe HTTP error object. There is no mid-stream failure path in this revision.

### Protocol boundaries

The shared pipeline first renders the answered `RouterResult` as the same OpenAI `ModelResponse` shape used by the existing Chat route (actual model, text/tool calls, measured usage and optional provider `finish_reason`), without another upstream call. Carry an optional provider `finish_reason` through `Completion`, `TextChunk`, and `RouterResult` without changing legacy Chat's existing response mapping. The protocol adapters consume that object; reasoning or provider fields the router never returned are not reconstructed.

The Anthropic path uses a small bounded translator because the locked 1.100.5 tree does not expose the later `translate_anthropic_to_openai`/`translate_openai_response_to_anthropic` adapter pair. `AnthropicMessagesRequest` is the static wire-shape annotation only. Runtime input validation uses local Pydantic models with `extra='forbid'` for the R2 top-level allow-list and explicit validators for every accepted content/tool block and `cache_control` marker. Unsupported fields or blocks receive a safe 400 after authentication/session validation and before hooks, profile loading, or upstream traffic. Outgoing JSON is validated with `AnthropicResponse.model_validate`. `system` becomes system history, tool_use/tool_result become assistant/tool history, and base64 images become data URLs without network retrieval; structured content and cache_control markers remain structured. The local boundary accepts text, base64 images and client tools; it rejects extended-thinking/signature replay rather than dropping it silently. The recipe sets `CLAUDE_CODE_DISABLE_THINKING=1` and `DISABLE_INTERLEAVED_THINKING=1`, so current Claude Code omits that unsupported request family. Tests cover unknown top-level fields, malformed blocks, invalid cache markers, and valid locked-type fixtures.

The Responses path calls the locked `LiteLLMCompletionResponsesConfig.transform_responses_api_request_to_chat_completion_request(...)` and `transform_chat_completion_response_to_responses_api_response(...)` pair, both verified in the 1.100.5 tree. Its documented conversion handles instructions, messages, images, function calls/results and supported reasoning history. The Responses subset replays reasoning history only when it contains readable `content`/`summary` or LiteLLM's own decodable signed thinking blocks. `compaction`, `compaction_summary`, `context_compaction`, and reasoning items whose only payload is an opaque `encrypted_content` are rejected with a safe 400 before translation and before any brain call; no history item is silently dropped. The route validates `store=false`, no previous_response_id and no server tools before invoking the bridge. Responses request validation uses a closed field policy. In addition to the fields enumerated in R3, r1 accepts `client_metadata`, `prompt_cache_key`, and `prompt_cache_options` as cache/client hints and neither forwards nor logs them. `include` is accepted only when absent, null, empty or `["reasoning.encrypted_content"]` (ignored); `stream_options` only when absent, null, or `include_obfuscation=false`; `service_tier` only when absent or null; and `text` only when absent or null. Any other value and every unknown field receives a safe 400 before translation. It never fabricates a reasoning output item. Final Responses objects are constructed/validated through the installed OpenAI SDK `Response` type; Anthropic objects use LiteLLM's declared `AnthropicResponse` type, so missing required fields fail in tests rather than reaching a harness. Negative fixtures cover every refused history item type, unknown fields and disallowed field values.

For Anthropic map `stop` to `end_turn`, `tool_calls` to `tool_use`, and `length` to `max_tokens`. For Responses map `stop`/`tool_calls` to `completed`, and `length` to `incomplete` with `incomplete_details.reason=max_output_tokens`; the buffered terminal SSE event is then `response.incomplete`, not `response.completed`. An unmappable provider reason produces the bounded upstream-protocol error rather than a fabricated `end_turn`/`completed`. Add capped-output JSON and SSE fixtures for both protocols.

Usage handling is explicit. Anthropic requires both provider-reported `prompt_tokens` and `completion_tokens`; if either is absent, return the bounded 502 after the single accounting entry and never default either field to zero. For Responses, usage is returned only when provider-reported prompt, completion, and total tokens are all present. If usage is absent or any of those fields is absent, set the final Responses `usage` to null, do not compute a total, and overwrite the locked bridge's synthetic `0/0/0` before SDK validation or SSE serialization. Optional cache/reasoning fields are copied only when reported. Existing Chat behavior is unchanged: it omits `usage` only when the provider reported none and otherwise forwards the reported fields as today.

Requested output tokens are capped by the selected profile's declared max_tokens. Temperature, top_p, tool_choice, parallel_tool_calls and reasoning effort travel only when requested. Reasoning summaries are not fabricated; output-schema features and any summary other than `"auto"` (accepted and ignored) receive a 400 rather than being silently discarded.

### Session affinity, not session persistence

The header parser is case-insensitive and applies this order:

1. `x-opencode-session` (explicit common header; configured by Hermes and natively emitted by Pi's `opencode` provider).
2. `x-claude-code-session-id`.
3. Codex `thread-id`, the stable rollout/conversation id.
4. Codex `session-id` when no thread id exists.

`x-client-request-id` is ignored as an independent source because it duplicates Codex's thread id and is not needed for precedence. The selected value is validated as `[A-Za-z0-9_-]{8,128}`. Only the request-scoped transport receives it: for LiteLLM HTTP `litellm_session_id=value` (what the library reads, and what fills a provider's native affinity header) plus the `x-litellm-session-id` request header, and that same header on the WebSocket handshake. It is not included in usage records, application state, files, logs, responses or URLs.

### Recipes and credentials

The common credential command is:

```text
mag claves crear harness --scope restricted --ruta /brain/v1 --metodo GET --metodo POST --caduca <owner-selected-date>
```

The value is printed once and assigned interactively to `MAG_HARNESS_KEY`; examples never print a real value. Claude Code receives it as `ANTHROPIC_AUTH_TOKEN` in the launching process, Codex reads `env_key`, Hermes reads `key_env`, and Pi interpolates `$MAG_HARNESS_KEY`. No command puts the value in argv or a settings file.

Hermes uses `base_url=http://127.0.0.1:PORT/brain/v1`, `key_env=MAG_HARNESS_KEY`, `transport=chat_completions`, and `session_affinity_header=x-opencode-session`; model selection is shown as `/model custom:<provider>:<model>`. Pi's `models.json` provider entry uses id `opencode`, `baseUrl: "http://127.0.0.1:PORT/brain/v1"`, `api=openai-completions`, `authHeader=true`, and `apiKey: "$MAG_HARNESS_KEY"`. Both Hermes and Pi recipes use the same `<model>` placeholder, documented as a profile id returned by `GET /brain/v1/models`. Documentation tests assert these exact endpoint, credential-reference, and selection fields.

Pi deliberately uses provider id `opencode`: its checked provider-session source emits `x-opencode-session` for that provider id even with a loopback baseUrl. A differently named static custom provider would not provide that guarantee and is not presented as equivalent.

The Codex guide records the tested Codex version/source revision and includes its captured request, proving that the documented configuration stays inside this boundary. The guide states that a Codex session which has reached opaque compaction is outside r1.

Raycast's stock extension is documented as incompatible with this local surface because its Console URLs are constants. The guide does not tell the owner to edit that third-party installation or send a local credential to Console. It publishes the route, restricted-key and native-session contracts for the separate owner-approved local Raycast extension spec; C-14 is not complete until that extension also merges.

### Focused verification

The four new harness test modules add no `skip`/`xfail` and run on both Windows and Linux. Final validation runs:

```bash
uv run --locked python -m pytest tests/multiagentg/test_harness_protocols.py tests/multiagentg/test_harness_routes.py tests/multiagentg/test_brain_request_options.py tests/multiagentg/test_harness_guide.py -o addopts="" -q --noconftest -p no:cacheprovider
```

The executed-test summary must record `0 skipped`. The seven gates and `mag capas --check` also run on the final head; pre-existing spec 019 skip debt is reported separately and is not claimed closed by this spec.

## Design decisions

- Isolate raw-brain protocols under `/brain/v1` to preserve the vendor's conversation-oriented `/v1/responses` contract.
- Reuse one execution pipeline so protocol parity cannot bypass hooks, failover, budgets or accounting.
- Emit buffered standards-shaped SSE because that is what the current router can prove; do not simulate incremental upstream behavior.
- Forward only ephemeral session affinity to the configured LLM transport; never create a second session store.
- Use native harness fields and env-var references, with Pi's provider id chosen specifically to retain its native session header.
