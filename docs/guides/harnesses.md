# Local harness recipes

How to point Claude Code, Codex, Hermes and Pi at the brains of this machine,
and where the stock Raycast extension stands.

`mag server` serves two own brain surfaces on loopback:

- `/v1` — the legacy OpenAI Chat Completions and model list, unchanged.
- `/brain/v1` — the harness gateway of spec 039: `GET /brain/v1/models` and
  `POST /brain/v1/chat/completions`, `/brain/v1/messages` (Anthropic Messages)
  and `/brain/v1/responses` (OpenAI Responses).

All of them go through the same execution pipeline: hooks, profile selection,
failover, budgets, usage accounting, `X-Routed-Via` and safe error statuses.
Nothing is stored by the gateway and no response can be retrieved later.

The `PORT` in every recipe is the port `mag server` listens on (it prints it,
and `127.0.0.1` is the only bind the product makes).

## The one restricted key

Every harness uses the same restricted key: it reads the model list and posts
completions under `/brain/v1`, and nothing outside it.

```text
mag claves crear harness --scope restricted --ruta /brain/v1 --metodo GET --metodo POST --caduca <owner-selected-date>
```

The value is printed once. Keep it only in the environment of the process that
launches the harness, never in a file, a settings screen or the command line
of another program:

```powershell
$env:MAG_HARNESS_KEY = "<the value printed once>"
```

The model a harness asks for is a profile id, exactly as
`GET /brain/v1/models` returns it. The recipes below write it as `<model>`.

## Session affinity

Every `/brain/v1` protocol reads the same optional session header, case
insensitively, in this order:

1. `x-opencode-session` (the explicit common one; Hermes sets it and Pi emits
   it natively for the `opencode` provider),
2. `x-claude-code-session-id`,
3. Codex `thread-id`,
4. Codex `session-id`.

`x-client-request-id` is not a separate identity. The selected value must be
8-128 ASCII letters, digits, `_` or `-`; an invalid selected value is a 400
before any brain call. A valid one travels only to the configured brain, in the
`x-litellm-session-id` header of that request (HTTP) or of the handshake
(WebSocket): it is never persisted, logged, echoed, used as a credential, and
none is invented when the header is absent. A DEBUG log level is the exception:
LiteLLM then writes whole requests to the log.

Usage is copied field by field, never computed: `prompt_tokens` becomes
`input_tokens`, `completion_tokens` becomes `output_tokens`, and the cache
read/write counts become `cache_read_input_tokens`/`cache_creation_input_tokens`.
OpenAI's `prompt_tokens` includes the cached tokens while Anthropic's
`input_tokens` does not, but the gateway neither adds nor subtracts: the
provider's own numbers travel as it reported them.

## Claude Code

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:PORT/brain
export ANTHROPIC_AUTH_TOKEN=$MAG_HARNESS_KEY
export CLAUDE_CODE_DISABLE_THINKING=1
export DISABLE_INTERLEAVED_THINKING=1
claude
```

Claude Code appends `/v1/messages`, so it reaches `/brain/v1/messages`. The two
flags are part of the recipe, not a preference: r1 does not replay extended
thinking or its signatures, and the documented subset is what the local
translator accepts. Current Claude Code also sends `metadata` (its user id) and
`output_config` (an effort); both are accepted with their type and bounds and
ignored: they never reach the brain request.

## Codex

Codex reads its provider from `~/.codex/config.toml`. `wire_api` must be
`responses`: current Codex rejects the chat wire. The model line names the
profile, and the key comes from the environment through `env_key`, never from
the file.

```toml
model = "<model>"
model_provider = "mag"
model_reasoning_summary = "none"
web_search = "disabled"

[model_providers.mag]
name = "mag"
base_url = "http://127.0.0.1:PORT/brain/v1"
env_key = "MAG_HARNESS_KEY"
wire_api = "responses"
```

`codex` or `codex exec "..."` then talks to `/brain/v1/responses`.

Tested against **Codex CLI 0.179.0** (`codex-cli 0.179.0`, `codex_exec/0.179.0`
user agent) on 2026-12-22. Its captured request is recorded below. Codex also
sends `include: ["reasoning.encrypted_content"]`, a `message_user` namespace
tool and, unless summaries are disabled, `reasoning.summary = "auto"`: the
gateway accepts them as hints and ignores them. Encrypted reasoning is never
returned, the `message_user` namespace is the harness's own client-side tool
and is not forwarded to the brain, and no reasoning summary is fabricated.
`model_reasoning_summary = "none"` and `web_search = "disabled"` keep the
request minimal; the `multi_agent` and `goals` namespaces were turned off for
the capture with `--disable multi_agent --disable goals` and are not part of
the subset. A Codex session that has reached opaque compaction is outside r1:
the gateway refuses `compaction`, `compaction_summary` and `context_compaction`
items instead of dropping them. It also refuses a `function_call_output` whose
`function_call` is not earlier in the same input, an image that is not an inline
base64 `data:` URL, and unknown keys inside an input item.

### Captured Codex request

The body below is abridged from the real request `codex exec --skip-git-repo-check "hola"`
sent to `/brain/v1/responses`; every top-level field and its value is kept, and
the long strings and item lists are shortened with `<...>`. The headers carried
`thread-id` and `session-id` (the same rollout id), which the session contract
reads as affinity metadata.

```json
{
  "model": "<model>",
  "stream": true,
  "store": false,
  "tool_choice": "auto",
  "parallel_tool_calls": true,
  "reasoning": {},
  "include": ["reasoning.encrypted_content"],
  "prompt_cache_key": "<rollout id>",
  "client_metadata": {"x-codex-turn-metadata": "<turn metadata JSON>"},
  "input": [
    {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "<system prompt>"}]},
    {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hola"}]}
  ],
  "tools": [
    {"type": "function", "name": "exec_command", "description": "<...>", "strict": false, "parameters": {"type": "object", "properties": {}}},
    {"type": "namespace", "name": "message_user", "tools": []}
  ]
}
```

## Hermes

The provider settings (in Hermes' provider configuration) are exactly these:

```yaml
base_url: http://127.0.0.1:PORT/brain/v1
key_env: MAG_HARNESS_KEY
transport: chat_completions
session_affinity_header: x-opencode-session
```

and the model is selected from the conversation with:

```text
/model custom:mag:<model>
```

`custom:<provider>:<model>` is Hermes' own form; the provider is the one
declared above, and `<model>` is the profile id.

## Pi

Pi's `models.json` provider entry. The provider id is `opencode` on purpose:
Pi's provider-session source emits the native `x-opencode-session` header for
that id even against a loopback `baseUrl`, and a differently named static
provider would not have that guarantee. `$MAG_HARNESS_KEY` is interpolated by
Pi from the environment; `authHeader: true` sends it as the authorization
header.

```json
{
  "id": "opencode",
  "baseUrl": "http://127.0.0.1:PORT/brain/v1",
  "api": "openai-completions",
  "authHeader": true,
  "apiKey": "$MAG_HARNESS_KEY",
  "models": [{"id": "<model>"}]
}
```

## Raycast: the stock extension is not a local-harness recipe

The stock Raycast extension is **not** compatible with this local surface and
this guide does not present it as one. Its checked source hardcodes the
Console configuration and inference endpoints and it has no base-URL
preference at all:

- `package.json` exposes only an `apiKey` preference;
- `src/console.ts` at `raycast/extensions@ba99ef6f5764e02b1fba5952aca8c8c965cfd3d9`
  hardcodes `https://opencode.ai/console/api/config` and
  `https://opencode.ai/inference/openai/v1`;
- `src/models.ts` at `raycast/extensions@3f42fda80507b254e1babd171549a80dfe9afa68`
  hardcodes `https://opencode.ai/inference`.

Never send a MultiAgentG credential to Console or patch the installed
third-party extension.

The owner-approved separate local Raycast extension spec consumes this
gateway's stable contract:

- `GET /brain/v1/models` and `POST /brain/v1/{chat/completions,messages,responses}`
  on `127.0.0.1` with one restricted key (`--ruta /brain/v1 --metodo GET
  --metodo POST`);
- the native session headers as bounded opaque affinity metadata:
  `x-opencode-session` first, then `x-claude-code-session-id`, then Codex
  `thread-id`, then `session-id`, 8-128 ASCII letters, digits, `_` or `-`.

C-14 stays open until that extension is implemented and merged, and the
parity tracker keeps its entry until every row closes.
