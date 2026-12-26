# Design · Spec 020 · Direct websearch provider clients

- **Patterns:** none; the implementation extends the existing registry/client pipeline with standard-library HTTP adapters.

## The problem

Each provider has a different request and result schema, while the existing pipeline accepts only `{titulo,url,resumen}`. The adapters must be exact but must not leak credentials, add SDKs or move policy into provider code.

## How it is solved

| Piece | File | Responsibility |
|---|---|---|
| HTTP adapters | `infrastructure/web/providers_http.py` | Four small clients and a bounded JSON HTTP helper; no registry or policy decisions. |
| Registry | `infrastructure/web/providers.py` | Add the four immutable `SearchProvider` entries and `ask_of` dispatch; keep one closed registry. |
| Tests | `tests/multiagentg/test_websearch_providers.py` and `tests/multiagentg/test_web_search.py` | The new file covers fake-transport request/normalization/error/secret cases. Update the existing registry assertion to the five sorted names. Pipeline tests select each new provider through ask_of and prove one count per successfully returned answer, including an empty result list, no count on every provider exception, and unchanged user-declared cost with no inferred price. Legacy `test_web_investigar.py` and `test_limite_frecuencia.py` remain unchanged. |
| Guide | `docs/guides/web-search.md` | Document provider ids, environment secret names and the direct/hosted boundary. |
| Release | Eight existing version-bearing files | Synchronize `pyproject.toml`, `uv.lock`, installer, three desktop files, issue template and release fixture. |

The HTTP helper accepts a prepared request, disables environment proxies with an empty proxy handler and refuses every redirect before another destination can receive a credential. One monotonic 30-second wall budget covers connection, request transmission, headers and the complete body read; a per-operation socket timeout alone is insufficient. Read incrementally through 2 MiB plus one byte, reject overflow without truncation, then decode strict UTF-8 JSON. Never perform an unbounded read. A non-object top-level response is an error.

Normalize in provider array order and retain the first `max_results` valid items; malformed entries do not consume the cap. A URL is a string with at least one non-whitespace character and is returned unchanged. Exa reads `results`: title is required string and missing/null/non-string skips; missing highlights means `[]`, while null, a non-list or any non-string member skips. Firecrawl requires `success is True` and reads `data.web`: missing title/description becomes `""`, while null or non-string skips. Parallel reads `results`: missing/null title becomes `""`, any other non-string title skips; excerpts is required and must be a list containing only strings, with missing, null, a non-list or any non-string member skipping the item. TinyFish reads `results`: title and snippet are required strings, with missing, null or non-string values skipping the item. Non-dictionary items are skipped and wrong types are never stringified. Exa highlights and Parallel excerpts are joined with `\n` before the 500-character truncation. Empty result arrays are valid, while wrong top-level shapes and Firecrawl `success=false` are errors. Tests include a malformed item before a valid item with `max_results=1`.

Exa, Firecrawl and Parallel validate key presence before constructing/opening a request. TinyFish omits `X-API-Key` when its optional key is empty and lets the provider's documented 401/free-allowance behavior decide. Absence means exactly `api_key == ""`; keys are never stripped or normalized. For Exa, Firecrawl and Parallel an empty value fails before request construction, while every nonempty value is sent unchanged. TinyFish omits `X-API-Key` only for the empty string and sends every nonempty value unchanged. Tests cover `""`, `" "`, and a sentinel key with leading/trailing whitespace, including socket/no-socket assertions. Firecrawl rejects over-500-character queries and TinyFish over-2000-character queries before transport.

Only 2xx responses enter success normalization. Exa, Parallel and TinyFish accept any 2xx; Firecrawl accepts exactly HTTP 200 and additionally requires `success is True`, while every other Firecrawl status is an HTTP error. Thus an empty 204 for Exa, Parallel or TinyFish becomes `invalid response`, while Firecrawl 201/204 uses `HTTP <status>`. Tests cover 200, 201 and 204 for every provider.

All four adapters raise `ProviderSearchError(ValueError)`. Messages, including any suffix, never exceed 256 characters and use only these fixed forms: `<Label>: <ENV_NAME> is not configured`; `<Label>: query exceeds <N> characters`; `<Label>: HTTP <status>`; `<Label>: request timed out`; `<Label>: network failure`; `<Label>: response exceeds 2 MiB`; and `<Label>: invalid response`. Invalid UTF-8, invalid JSON, wrong top-level/provider shapes and Firecrawl `success=false` use `invalid response`; redirects and HTTP error statuses use `HTTP <status>`.

For any HTTP error, append `\nRetry-After: <original-value>` only when the value is either 1–10 ASCII digits or an HTTP-date accepted by `email.utils.parsedate_to_datetime`, contains no control characters and is at most 64 ASCII characters. Otherwise omit it. Copy no other header. Close HTTP error responses and raise sanitized errors with `from None`; never include raw bodies, exception text, URLs, request headers or credentials. Tests assert exact messages and length, 429/503 Retry-After handling, invalid/overlong values, and secret/body/exception sentinels including traceback-rendered logs.

## Design decisions

- Exa uses highlights rather than full-page scraping; Firecrawl omits `scrapeOptions`, so its documented title/description shape is sufficient and avoids extra scraping cost/content.
- Parallel sends the same user query as objective and one keyword query; excerpts are joined with `\n` before the existing 500-character truncation. This duplicate objective/single-query payload is intentional for compatibility with the selected behavior and R2's exact-body contract. The provider page's general quality guidance does not authorize changing it without a spec revision.
- TinyFish sends only the documented defaults needed by the tool contract; the client takes at most `max_results` items from the returned array.
- All adapters return ordinary dictionaries to `ask_of`; the pipeline remains provider-name agnostic.
- Automated tests monkeypatch the module's URL opener or inject an equivalent narrow transport seam; no provider socket is opened.
- Hosted `claude-agent` is not registered by this spec: registering an unavailable connector would produce a false provider claim. It is implemented and tested by its own spec before the hosted row is marked complete.
