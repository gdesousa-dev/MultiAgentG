# ADR-0083 · Stateless local harness protocols and a local Raycast extension

- **Status:** accepted
- **Date:** 2026-12-12 · **Decides:** owner

## Context

C-14 requires harness recipes and a session-header contract. Current Claude Code requires Anthropic Messages and current Codex requires OpenAI Responses. The product's own `/v1` exposes stateless Chat Completions, while the vendor's `/v1/responses` creates and waits for a vendored agent conversation. Using that route for Codex would nest one coding agent inside another rather than call the selected raw brain.

Session ids are useful for provider cache affinity but must not create a new credential or session store. The stock Raycast extension's checked source hardcodes the reference Console configuration/inference URLs and offers no local base URL. The owner considered that limitation separately from the protocol gateway.

## Decision

1. Add own authenticated POST routes under `/brain/v1` for Chat Completions, Anthropic Messages and OpenAI Responses, plus GET `/brain/v1/models` for discovery. All completions use the existing stateless BrainRouter, hooks, failover, accounting, budgets, loopback security and permissioned keys. Preserve the existing own `/v1/chat/completions`, `/v1/models` and the vendor's conversation-oriented `/v1/responses` unchanged. Model discovery exposes optional `context_window` only when the profile declares it and invents no capabilities.
2. Responses conversion uses the locked LiteLLM Responses-to-Chat bridge and its verified request/response transforms. Anthropic uses the locked request/response wire types plus one bounded local subset translator; the later public adapter pair is absent from the locked tree. Streaming is a valid buffered SSE serialization of the completed router result, not a claim of incremental upstream streaming.
3. Recognize native harness session headers only as bounded opaque request-scoped affinity metadata for LiteLLM HTTP/WebSocket. Do not persist, log, echo or authenticate with them and do not invent one when absent. Anthropic responses never invent usage; missing mandatory usage is an explicit upstream-protocol error.
4. Provide local Claude Code, Codex, Hermes and Pi recipes with credentials referenced from process environment variables. Claude Code's local recipe disables extended-thinking/signature replay explicitly. Pi uses provider id `opencode` to retain native per-session metadata.
5. Build a separately specified local Raycast extension for C-14 rather than claiming that the stock Console-only extension is compatible or excluding Raycast. Its UI/distribution, loopback endpoint configuration, restricted-key handling and native session contract require their own implementation and tests. It shares `/brain/v1` and never sends a MultiAgentG credential to Console.

## Consequences

Spec 039 can proceed for the four CLI/desktop harnesses and shared protocol gateway. A later Raycast spec is required for complete C-14 coverage and depends on spec 039's gateway. The new routes and optional transport parameters are public contracts requiring protocol, security, regression and documentation tests. No response retrieval, server-side response storage, public bind or telemetry is introduced.

## Alternatives discarded

- **Shadow `/v1/responses`:** would silently break the vendor's existing agent-conversation contract.
- **Use the vendor Responses implementation for Codex:** nests one coding agent inside another.
- **Use Chat Completions for current Codex:** current Codex rejects `wire_api="chat"`.
- **Persist session headers:** unnecessary for cache affinity and expands privacy/storage scope.
- **A static session id shared by every Pi conversation:** does not provide stable per-conversation identity.
- **Advertise or patch the stock Raycast extension as local-compatible:** its checked source has no local endpoint setting and patching a third-party installation is not maintainable.
- **Exclude Raycast from the goal:** rejected by the owner, who chose to build a local extension.
- **Build a generic protocol framework or handwrite Responses too:** only the bounded Anthropic subset needs local mapping; the locked Responses bridge covers structured content, tools and readable/decodable reasoning only, and opaque compaction is explicitly rejected in r1 (a Codex session that has reached it is outside r1), which preserves the owner's decision instead of pretending to replay what is opaque.
- **Require a newer LiteLLM just for its later Anthropic adapter pair:** unrelated runtime risk is not justified for the deliberately small local subset.
- **Claim incremental token streaming:** the current BrainRouter returns a complete result.

## Sources

- Owner, 2026-12-12, selected options: "Crear /brain/v1 (Recommended)" and "Construir extensión Raycast".
- `docs/architecture/reports/2026-11-12-parity-audit-deep.md`, C-14.
- `src/multiagentg/infrastructure/agent_server/agent_server.py` own Chat route and `vendor/openhands/agent_server/openai/{router.py,service.py}` conversation Responses route.
- Reference Console harness/session docs; Claude Code gateway docs; current Codex provider/client source; Hermes custom-provider docs; Pi provider-session source.
- Anthropic Messages and OpenAI Responses official contracts; locked LiteLLM Responses bridge/wire types and session-affinity docs.
- `raycast/extensions` stock `extensions/opencode` source at commits `ba99ef6f5764e02b1fba5952aca8c8c965cfd3d9` and `3f42fda80507b254e1babd171549a80dfe9afa68`.
- ADR-0002, ADR-0007, ADR-0039 and ADR-0077.
