# Model variants, per-model transport and `cache.ttl`

`brains.toml` declares, beside the bands and the ladder, three more things
about a model: the **variants** a user can request, the **transport** the
model is called over, and how long its provider **cache** lives. They are
read where the price is read — on the model of a `models` block, and on the
profile when it has a single model — and none of them changes the ladder,
the meaning of a `band`, or the failover.

Everything here is one declaration: the same `brains.toml` that
`llm_agente` seeds. There is no second file of models.

## `#variant`: a suffix the user writes

A model declares its variants as a table of name → suffix:

```toml
[[profiles]]
name = "remoto"
kind = "openai_compatible"
base_url = "https://api.ejemplo/v1"
model = "gpt-5"
band = "A"
api_key_env = "MAG_BRAIN_REMOTO_API_KEY"
variants = { high = "-high", mini = "-mini" }

# or, inside a models block, per model:
[[profiles.models]]
id = "gpt-5"
enabled = true
status = "active"
origen = "manual"
variants = { high = "-high" }
```

The user then asks for the **base model plus `#` plus the variant name**
(`openai/remoto/gpt-5#high`, the same three forms `/v1` already accepts), and
the call reaches the provider as **base + the declared suffix**
(`gpt-5-high`). The router keeps reporting the model as asked; the resolution
happens in the transport, before the request leaves the machine.

Two rules, both deliberate:

- the declaration carries the **suffix**, not the resolved id: what a
  provider calls a variant today is a string the profile owns;
- a variant the model does not declare is a **request error**
  (`INVALID_REQUEST`), which the router does *not* hop on
  (`NO_SALTAN`, P-080) — it resolves to nothing rather than to a model
  nobody asked for. A declared model id may not contain `#` either, so `#`
  only ever means "the variant that follows".

## The transport: `http` (of always) or `websocket`

```toml
transport = "websocket"
```

`http` is the call the product has always made. `websocket` speaks the same
chat over a websocket, with three concrete rules:

- **one connection per call**: handshake, one request frame, one answer
  frame, close. No session kept between calls, so nothing shared survives a
  request;
- **the endpoint is the `base_url` with the scheme swapped**
  (`http`→`ws`, `https`→`wss`); a `base_url` already written `ws://`/`wss://`
  is used as is;
- **the key goes in the handshake's `Authorization` header, never in the
  URL** (P-059), and a keyless profile sends no `Authorization` at all.

The frames use the chat API's own names (`model`, `messages`, `max_tokens`,
`tools`) and the answer is the same JSON the HTTP path reads back, so the
reported `Completion` and `Usage` mean exactly what they mean over HTTP —
including "the provider said nothing" as `usage=None` (P-115). The failures
map to the same `FailureKind` vocabulary, so the ladder decides the same way:
a rejected handshake with 401 is `AUTHENTICATION`, 403 `PERMISSION`, an
expired timeout `TIMEOUT`, and a connection that never answers or an answer
that is not the chat's JSON is `UPSTREAM`.

## `reasoning_effort`: a declared provider option

A single-model profile can declare the option beside `model`; a models block
declares it independently on each entry:

```toml
reasoning_effort = "none"

# or, inside a models block:
[[profiles.models]]
id = "qwen3:8b"
enabled = true
status = "active"
origen = "manual"
reasoning_effort = "low"
```

An explicit model value wins inside a models block. The profile-level value
applies only to the single-model form; it is not inherited as an undocumented
default across a models block. With no explicit value, `kind = "local"`
resolves to `reasoning_effort = "none"`, while other kinds omit the option.
There is no closed list of provider values and no inference from model names:
any non-blank string passes through unchanged, and blank or non-string TOML
values are configuration errors.

The direct agent LLM includes the resolved value, including when a variant
selects a model entry. The routed agent LLM does **not** include it:
`reasoning_effort` is not a public `/v1` request field. After `/v1` selects the
profile, the existing transport resolves the option and includes it in the
provider HTTP call or websocket JSON body, with the same variant, authentication,
timeout, retry, accounting and failover behavior as before (P-103). When the
router has already resolved a variant id, the transport maps it back only when
exactly one source produces that id. Exact model ids and variant producers
participate in the same uniqueness decision: an exact `m-fast` declaration and
model `m` with `fast = "-fast"` are ambiguous, so neither declaration is chosen
and the safe transport/default behavior applies.

`/brain/v1` is the door that does have the field (spec 039): what a request asks
for there wins over the brain's value for that call, and a request that does not
name it, whatever else it sends, gets the brain's value.

The pure direct-agent mapping still omits the option for a non-local profile
without an override. Applying that mapping after another profile is different:
the stateful vendor update restores the LLM class's declared `reasoning_effort`
default, because `model_copy(update=...)` would otherwise retain the previous
profile's value.

## `cache.ttl`: how long the model's cache lives

```toml
cache = { ttl_s = 900 }
```

In seconds, per model, and never inferred from a model name (the same rule
as a price). With the instant of the model's **last contact** it decides
when its provider cache is about to expire, with the warming loop's
arithmetic (B-16): the keep-alive goes out *before* the expiry, because a
late one finds the cache already gone and the first real call pays the cold
start anyway. The instants come from the same clock that loop uses — the
decision does not keep a second one — and a model that declares no `ttl` has
no window from here: its interval stays the one the service configures as a
whole.

The warming loop still applies its configured interval
(`WarmingConfig.interval_s`, the `MAG_AUTOMATIZACIONES_CALENTAMIENTO_*`
knob); making it read the per-model declaration is a change in that
service, outside this revision.

## What the failover keeps

The declarations do not touch the ladder: the router keeps one transport
(the one every caller already wires), the transport resolves the variant and
the per-model transport choice, and the bands and their order are exactly
where they were. The pin test runs the same failover script twice — a plain
`brains.toml` and one that declares the variant, the websocket transport and
the `cache.ttl` — and demands the same hop, the same bands and the same
text.

One measured caveat: a model declared `websocket` and measured by
`mag bench` keeps the profile's `timeout_s` and `max_tokens` (which the
websocket path honours) but not the bench's temperature-0 override, which is
a litellm path setting (`infrastructure/brain_profiles/transporte_acotado.py`).