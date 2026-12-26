# Spec 020 · Direct websearch provider clients

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-12 (autonomous approval under ADR-0078; independent review-r1 findings all applied)
- **Topic:** Add the owner-approved Exa, Firecrawl, Parallel and TinyFish clients to the existing websearch provider registry and normalized result pipeline.
- **Ticket:** N-22 / B-41 / ADR-0079
- **Decisions:** Uses ADR-0002, ADR-0007, ADR-0037 and ADR-0079. Creates no new product-policy decision.
- **Design:** `design.md` fixes the four HTTP contracts, normalized result shape and secret/error boundaries.
- **Depends on:** spec 015 merged first so the agent tool consumes this registry; the hosted `claude-agent` connection is a separate spec.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-05 | Four direct provider clients, exact request/normalization tests and provider documentation | `tasks-r1.md` | developed and audited |

## Why

The registry currently contains only Tavily and `ask_of` has only its client. ADR-0079 requires these direct providers. The four clients must be added through the existing pipeline, not through four new search paths or inferred pricing.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R1 | r1 | The registry adds `exa` (`EXA_API_KEY`, `https://api.exa.ai/search`), `firecrawl` (`FIRECRAWL_API_KEY`, `https://api.firecrawl.dev/v2/search`), `parallel` (`PARALLEL_API_KEY`, `https://api.parallel.ai/v1/search`) and `tinyfish` (optional `TINYFISH_API_KEY`, `https://api.search.tinyfish.ai`). Unknown names still fail instead of falling back. TinyFish alone omits `X-API-Key` when its optional key is absent and lets the provider answer; the other three missing keys fail before any socket. | Registry tests assert all five names including Tavily, exact endpoints/secrets, unknown-provider refusal and the four distinct missing-key behaviors. Absence means exactly `api_key == ""`; keys are never stripped or normalized. Tests cover `""`, `" "`, and a sentinel with leading/trailing whitespace, including socket/no-socket assertions. |
| R2 | r1 | Exa uses POST with `x-api-key`, JSON `{query, type:"auto", numResults:<provider cap>, contents:{highlights:true}}`; Firecrawl uses POST with Bearer auth and `{query, limit:<provider cap>}` with no scraping option. Parallel uses POST with `x-api-key` and `{objective:query, search_queries:[query], advanced_settings:{max_results:<provider cap>}}`. TinyFish uses GET with query parameters `query`, `location="US"`, `language="en"` and adds `X-API-Key` only when present. Firecrawl rejects queries over 500 characters and TinyFish over 2000 before opening a socket. Exa, Firecrawl and Parallel additionally send `Content-Type: application/json`; TinyFish sends no content-type header. Exact body means decoded JSON equality with precisely the documented members and no additional members, not byte order or whitespace. Exact TinyFish query means a parsed query mapping containing exactly `query`, `location=US` and `language=en`, with UTF-8/non-ASCII values round-tripping correctly. Header names are compared case-insensitively; automatically generated transport headers are excluded from the exact set. | Fake-HTTP tests inspect exact method, URL, headers and decoded body/parsed query for each provider, optional TinyFish auth and query-length boundaries, and prove no key appears in URL, decoded body or logs. |
| R3 | r1 | Every client returns existing `{titulo,url,resumen}` dictionaries with `resumen` truncated to 500 characters. Normalize in provider array order and retain the first `max_results` **valid** items; malformed entries do not consume the cap. A URL must be a string containing at least one non-whitespace character and is returned unchanged. Apply this exact matrix: **Exa** reads `results[]`; title is a required string, while missing/null/non-string title skips the item; missing highlights means `[]`, while null, a non-list value or any non-string member skips the item. **Firecrawl** requires HTTP-200 `success=true` and reads `data.web[]`; missing title or description becomes `""`, while null or a non-string value for either skips the item. **Parallel** reads `results[]`; missing/null title becomes `""`, any other non-string title skips the item; excerpts is required and must be a list containing only strings, while missing, null, a non-list value or any non-string member skips the item. **TinyFish** reads `results[]`; title and snippet are required strings, and missing, null or non-string values skip the item. Non-dictionary items are skipped. Join Exa highlights and Parallel excerpts with `\n` before truncation; never stringify wrong field types. Empty arrays are valid; wrong top-level shapes and Firecrawl `success=false` are errors, never fabricated results. | Per-provider fixtures prove exact paths plus normal, empty, malformed, null/missing/wrong-type fields, non-string list members, whitespace-only URLs, non-ASCII and over-500-character cases. A malformed item before a valid item with `max_results=1` proves valid-item cap order. |
| R4 | r1 | Clients use standard-library HTTP with environment proxies and redirects disabled, strict UTF-8 JSON, one 30-second wall-clock deadline covering connection/send/headers/full read, and an incremental 2 MiB cap read to one byte over and rejected rather than truncated. Only 2xx responses enter normalization: Exa, Parallel and TinyFish accept any 2xx; Firecrawl accepts exactly 200 and additionally requires `success is True`, while every other Firecrawl status is an HTTP error. All adapters raise `ProviderSearchError(ValueError)` with messages that never exceed 256 characters including any suffix, using only `<Label>: <ENV_NAME> is not configured`, `<Label>: query exceeds <N> characters`, `<Label>: HTTP <status>`, `<Label>: request timed out`, `<Label>: network failure`, `<Label>: response exceeds 2 MiB` or `<Label>: invalid response`. Invalid UTF-8/JSON/top-level/provider shapes and Firecrawl `success=false` use `invalid response`; redirects and HTTP error statuses use `HTTP <status>`. For any HTTP error append `\nRetry-After: <original-value>` only when it is 1–10 ASCII digits or an HTTP-date accepted by `email.utils.parsedate_to_datetime`, contains no control characters and is at most 64 ASCII characters; otherwise omit it. Close HTTP error responses and raise sanitized errors with `from None`, without raw bodies, exception text, URLs, request headers or credentials. | Socket-refusal, optional-key, slow-drip deadline, redirect, exact/one-byte-over cap, invalid UTF-8/JSON, 200/201/204 per provider and 400/401/402/403/404/408/429/500/503 tests assert exact messages/length, Retry-After grammar and secret/body/exception sentinels including traceback-rendered logs. |
| R5 | r1 | `ask_of` dispatches each provider through `web/search.py` without changing the policy, gate, limiter or accounting contracts. Cost remains only the user-declared `cost_per_query`; provider documentation prices are never inferred into accounting. | Pipeline tests prove provider selection, one count per answer, no count on failure and no inferred price. |
| R6 | r1 | The change adds no SDK dependency, real-provider test traffic, hosted-account flow or second HTTP search route; spec 015's tool and the legacy route keep their contracts. Runtime/version sources change together. | Import/dependency checks, fake-transport-only tests, existing websearch/tool tests and version/lock checks pass. |

## Official contracts checked

- Exa: `https://docs.exa.ai/reference/search` (POST `/search`, `x-api-key`, `type`, `numResults`, highlights).
- Firecrawl: `https://docs.firecrawl.dev/api-reference/endpoint/search` (POST `/v2/search`, Bearer, `query`, `limit`, optional scrape formats).
- Parallel: `https://docs.parallel.ai/api-reference/search` (POST `/v1/search`, `x-api-key`, objective/search_queries/max_results, excerpts).
- TinyFish: `https://docs.tinyfish.ai/tinysearch/api/search.md` and `https://docs.tinyfish.ai/tinysearch/reference` (GET `api.search.tinyfish.ai`, `X-API-Key`, title/snippet/url, rate/error forms).

## Problems this spec closes

None directly: P-124 is the aggregate parity tracker and stays open until every buildable row closes. `PROBLEMS.md` and ADR-0079 were checked on 2026-12-05.

## Out of scope

- The hosted `claude-agent` account connector and its WebSearch flow; it needs its own spec because no such connector exists in `src/`.
- Random-provider failover, cooldown persistence or new policy knobs not required by the deep-audit row.
- Real API calls, price-table inference, new third-party SDKs or telemetry.

## Final validation

Pending.
