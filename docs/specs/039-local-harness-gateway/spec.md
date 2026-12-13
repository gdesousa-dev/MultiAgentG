# Spec 039 · Local harness gateway and recipes

- **Status:** in progress
- **Approval:** approved autonomously under ADR-0078 on 2026-12-13 after all review-r1 findings were applied; ADR-0083 owner decision accepted on 2026-12-12
- **Topic:** Let Claude Code, Codex, Hermes and Pi use the configured brains through local stateless protocol adapters, stable session-affinity metadata and secret-free loopback recipes.
- **Ticket:** C-14
- **Decisions:** Uses ADR-0002, ADR-0007, ADR-0009, ADR-0010, ADR-0026, ADR-0030, ADR-0039, ADR-0077 and ADR-0083 (`docs/adr/0083-stateless-local-harness-protocols-and-raycast-extension.md`).
- **Design:** `design.md` fixes route isolation, protocol mappings, buffered SSE, generation options and native session-header precedence.
- **Depends on:** `fix/sesion-reinicio-pc` merged first so the correction branch's final routing and security fixes are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-12 | Stateless harness protocols, session affinity, four local recipes and the contract consumed by the separate local Raycast spec | `tasks-r1.md` | open |

## Why

C-14 records that `/v1/chat/completions` exists but the product has neither harness recipes nor a session-header contract. Current Claude Code speaks Anthropic Messages and current Codex accepts only `wire_api = "responses"`; neither can use the existing Chat Completions route. The vendor's `/v1/responses` starts and waits for a vendored agent conversation, so it is not a stateless brain endpoint for another coding harness and must not be silently replaced. Pi only adds its native `x-opencode-session` automatically when the provider id is `opencode`/`opencode-go` or the host is the reference service. The stock Raycast extension hardcodes the reference Console configuration and inference URLs and exposes no local base-URL setting.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | Extract the existing own `/v1` brain execution into one shared infrastructure service and mount equivalent POST `/brain/v1/chat/completions`, `/brain/v1/messages` and `/brain/v1/responses` plus GET `/brain/v1/models`. The model list keeps the existing OpenAI fields and adds optional `context_window` only when BrainProfile.contexto_tokens declares it; no capability is inferred. Profile selection, pre-message hooks, failover, budgets, usage accounting, routed/band headers and safe error statuses occur exactly once per call. Existing `/v1/chat/completions`, `/v1/models` and the vendor's conversation-oriented `/v1/responses` remain unchanged. | Route-equivalence and regression tests compare old/new Chat/models behavior, prove one router invocation/accounting entry per completion and verify that vendor `/v1/responses` still creates its agent conversation rather than being shadowed; model fixtures cover present/absent context_window. |
| R5 | r1 | Define one case-insensitive session contract for all three `/brain/v1` protocols: `x-opencode-session` wins, then `x-claude-code-session-id`, then Codex `thread-id`, then `session-id`; `x-client-request-id` is not treated as a separate identity. Accept 8–128 ASCII letters/digits/`_`/`-`, reject a selected invalid value with 400 before any brain call, and pass the opaque value only as request-scoped `metadata.litellm_session_id` for LiteLLM HTTP or `x-litellm-session-id` on the WebSocket handshake. Do not persist it, log it, echo it, use it as a credential or invent one when absent. | Header-matrix tests cover precedence, case, valid/invalid values, conflicting Codex ids and absence; transport spies prove the exact metadata/handshake mapping and inspect state files/logs to prove no session-id persistence or disclosure. |
| R7 | r1 | Add `docs/guides/harnesses.md` with exact working local recipes: Claude Code uses `ANTHROPIC_BASE_URL=http://127.0.0.1:PORT/brain`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_DISABLE_THINKING=1` and `DISABLE_INTERLEAVED_THINKING=1`; Codex uses `base_url=http://127.0.0.1:PORT/brain/v1`, `env_key=MAG_HARNESS_KEY` and `wire_api="responses"`; Hermes uses `base_url=http://127.0.0.1:PORT/brain/v1`, `key_env=MAG_HARNESS_KEY`, `transport=chat_completions`, and `session_affinity_header=x-opencode-session`; model selection is shown as `/model custom:<provider>:<model>`. Pi's `models.json` provider entry uses id `opencode`, `baseUrl: "http://127.0.0.1:PORT/brain/v1"`, `api=openai-completions`, `authHeader=true`, and `apiKey: "$MAG_HARNESS_KEY"` so its native session metadata applies. Both Hermes and Pi recipes use the same `<model>` placeholder, documented as a profile id returned by `GET /brain/v1/models`. The Codex guide records the tested Codex version/source revision and includes its captured request, proving that the documented configuration stays inside this boundary. The guide states that a Codex session which has reached opaque compaction is outside r1. Show the single restricted-key creation command with `--ruta /brain/v1 --metodo GET --metodo POST` and keep the printed value only in the current process environment. | Documentation tests parse the TOML/YAML/JSON snippets and assert these exact endpoint, credential-reference, and selection fields, plus transport fields, Claude compatibility flags, provider id, session fields, env-only credential references and model placeholders; captured request fixtures prove each recipe reaches its intended route and native header contract and that the captured Codex request stays inside the Responses field boundary. |
| R8 | r1 | The guide states precisely that the stock Raycast extension is not a local-harness recipe: its checked source hardcodes Console config/inference endpoints and has no base-URL preference. Do not advertise stock Raycast as compatible or send a MultiAgentG credential to Console. Document the stable `/brain/v1` route, restricted-key and native-session contracts that the owner-approved separate local Raycast extension spec will consume. | Documentation/source-contract tests check the pinned stock-source URLs, the non-compatibility statement and the explicit downstream extension contract; parity mapping keeps C-14 open until both this spec and the separate local Raycast extension are merged. |
| R9 | r1 | Update product/version sources together, API/layer documentation, parity coverage and `HANDOFF.md` evidence. Add no protocol SDK or harness runtime as a production dependency. The four new harness test modules add no `skip`/`xfail` and run on both Windows and Linux. | Final validation runs `uv run --locked python -m pytest tests/multiagentg/test_harness_protocols.py tests/multiagentg/test_harness_routes.py tests/multiagentg/test_brain_request_options.py tests/multiagentg/test_harness_guide.py -o addopts="" -q --noconftest -p no:cacheprovider` and records `0 skipped` in the executed-test summary. The seven gates, `mag capas --check`, docs/snippet tests and final focused harness suites also run on the final head; CI identifies the exact SHA. Pre-existing spec 019 skip debt is reported separately and is not claimed closed by this spec. |

## Official contracts checked

- Reference Console harness and session documentation, including Claude Code, Codex, Hermes, Pi and Raycast pages.
- Claude Code gateway documentation: `ANTHROPIC_BASE_URL`, bearer credential and `x-claude-code-session-id`.
- Current Codex source/configuration: Responses-only `wire_api`, `store=false`, `stream=true`, `session-id` and stable `thread-id`.
- Hermes custom-provider documentation: `transport`, `key_env`, `session_affinity_header` and `/model custom:<provider>:<model>`.
- Pi provider/model documentation and provider-session source: provider id `opencode`, native `x-opencode-session`, `$ENV` apiKey interpolation and `authHeader`.
- Anthropic Messages and OpenAI Responses official request/response/SSE contracts.
- Locked LiteLLM `AnthropicMessagesRequest`/`AnthropicResponse` wire types and `LiteLLMCompletionResponsesConfig` Chat bridge, plus session metadata/header and generation-parameter documentation/source.
- Raycast extension `package.json`, `src/console.ts` at `raycast/extensions@ba99ef6f5764e02b1fba5952aca8c8c965cfd3d9` and `src/models.ts` at `raycast/extensions@3f42fda80507b254e1babd171549a80dfe9afa68`: Console-only endpoints and API-key preference.

## Problems this spec closes

| ID | Entry | Test (its Verification) |
|---|---|---|
| P-124 | Aggregate parity tracker; C-14 only, not the whole tracker | For C-14, acceptance requires R1–R9 plus the separate local Raycast extension's implementation/tests. P-124 remains until every other audit row is closed; the entry is not deleted by this spec alone. |

## Out of scope

- The vendor's agent-conversation Responses semantics, response retrieval or server-side response storage.
- Public bind, non-loopback clients or credential-bearing config snippets. The local Raycast extension's UI/distribution is implemented by its own later spec, not this gateway spec.
- Persisting session-header values or turning them into authentication/conversation identifiers.

## Final validation

Pending.
