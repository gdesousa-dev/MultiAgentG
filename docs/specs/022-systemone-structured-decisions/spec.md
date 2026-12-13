# Spec 022 · Local System One structured decisions

- **Status:** in progress
- **Approval:** orchestrator, 2026-12-06 (ADR-0078 autonomous approval after applying every review-r1 finding)
- **Topic:** Expose `POST /v1/systemone` as an authenticated local compatible route that validates and forwards noul/choice/score requests to TypeSafe.
- **Ticket:** B-43 / N-23 / ADR-0079 / owner local-route decision of 2026-12-06
- **Depends on:** `fix/sesion-reinicio-pc` merged first so authentication, usage accounting and CI fixes are included.

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-06 | Local System One route, TypeSafe adapter, typed answers, accounting and fake-transport tests | `tasks-r1.md` | not opened |

## Why

The owner selected a local `/v1/systemone` endpoint rather than a client-only command. TypeSafe publishes an exact structured-decision contract, and the product must preserve it without coercing answers through a text-generation model or exposing credentials.

## Requirements

| ID | Rev | Requirement | Test |
|---|---|---|---|
| R3 | r1 | For every type, `instructions` is optional and accepts string/object/array/null. Noul requires only `type`; optional criteria is null or an object whose optional `true`/`false` values accept string/object/array/null, including `{}` and one-sided forms. Choice requires a criteria object with 1–255 entries whose values accept string/object/array/null. Score requires an ordered criteria array with 1–10 string/object/array entries, never null. Values are forwarded without coercion. | Tests cover omitted instructions, empty/one-sided Noul criteria, structured/null values per type including Score-null refusal, 0/1/255/256 Choice entries, 0/1/10/11 Score levels and exact decoded JSON forwarding. |
| R4 | r1 | The adapter sends the original parsed request value to `https://api.typesafe.ai/v1/systemone` with Bearer `TYPESAFE_API_KEY`, JSON content type, `trust_env=False` and one 30-second wall-clock deadline covering DNS/connect/send/headers/full body. Redirects are not followed. Responses are read incrementally to 2 MiB plus one byte and rejected over 2 MiB before strict UTF-8/JSON parsing. A missing/blank key returns 500 before any socket; no key enters URL, body, logs or error output. | Fake transport inspects method/URL/headers/decoded body/deadline/proxy behavior, slow-drip timeout, exact/one-byte-over cap, redirect refusal and missing-key/secret sentinels. |
| R6 | r1 | HTTP 200 success requires string `model`, `usage` with integer `input_tokens`/`output_tokens` (booleans excluded), and `answers` keys exactly equal to request question names. Each answer type matches its question and official required fields. Noul carries `type`/`noul`; Choice carries `type`/`choice`/`confidence`/`probabilities`, with choice naming a requested criterion and probability keys equal to criteria keys; Score carries `type`/`score`/`confidence`/`legend`/`probabilities`, with legend/probability keys exactly string indices `0..len(criteria)-1` and legend values equal to criteria in order. No confidence, probability sum or weighted score is recomputed. | Mixed/per-type tests assert exact payload identity and reject missing/extra answers, wrong types, criteria/probability/legend mismatches and malformed usage without partial success. |
| R8 | r1 | Only after complete success validation, call `app.state.uso_v1.contar` once with `perfil="systemone"`, `modelo=response["model"]`, `uso=Usage(prompt_tokens=input_tokens, completion_tokens=output_tokens)` and `precio=None`, leaving ambitos/ahora at defaults and total/cache/reasoning fields None. Construct Usage directly so 0/0 remains real; no failed request is counted and no second accumulator or inferred price exists. | Mounted-route tests prove ledger identity, prompt/completion totals including 0/0, response model identity and no entry for every failure class. |
| R9 | r1 | Add no SDK dependency, text-generation parsing, image/box/assets flow, real-provider test traffic or second System One route. Runtime/version sources change together and the guide documents invocation and secret handling. | Existing API/version/lock tests, fake-only transport checks and guide verification pass. |

## Official contracts checked

- `https://docs.typesafe.ai/api` — System One request/response, state forms, question schemas and answers.
- `https://docs.typesafe.ai/primitives/noul.md` — noul probability and optional true/false criteria.
- `https://docs.typesafe.ai/primitives/choice.md` — selected choice, probabilities and confidence.
- `https://docs.typesafe.ai/primitives/score.md` — weighted score, legend, probabilities and confidence.

## Problems this spec closes

None directly: P-124 remains the aggregate parity tracker. `PROBLEMS.md`, ADR-0079 and the current usage/accounting implementation were checked on 2026-12-06.

## Out of scope

- Box/image/assets/multipart flows and OpenAI-compatible text-generation fallback.
- Parallel's `/v1/decisions` grounded-web-evidence endpoint; it is a different provider contract.
- Real TypeSafe/Console calls in automated tests, price inference or a second accounting store.

## Final validation

Pending.
