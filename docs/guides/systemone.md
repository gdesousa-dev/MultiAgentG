# System One: the local structured-decision route

`POST /v1/systemone` asks a TypeSafe System One model a set of named questions
about one piece of content and returns its structured answers. It is a local
route of `mag server`, not a chat completion: the request and the answer are
JSON values that travel unchanged, and nothing is turned into a prompt.

The official contract is TypeSafe's OpenAPI for `POST /v1/systemone`
(`https://api.typesafe.ai/openapi.json`). This route is the text-only part of it:
the three question families `noul`, `choice` and `score`. The image flow (`box`
questions, `assets`, multipart) is refused before any upstream traffic.

## Authentication

The same credential as every `/v1` route: `Authorization: Bearer <session
token>`, from a loopback client, with a loopback `Host` and no foreign `Origin`.
The permission keys of the vault are admitted too, with their scope. The
approval credential of the confirmation tray is not: it only covers its own
routes and is refused here with a 403.

A request is decided in this order, and a refusal costs nothing upstream:

1. the 32 MiB body cap → `413`;
2. loopback and credentials → `401` / `403`;
3. the JSON body and its schema → `422`;
4. the TypeSafe exchange.

## The request

```json
{
  "model": "jev-latest",
  "state": {"mensaje": "Me cobraron dos veces este mes."},
  "questions": {
    "billing": {"type": "noul", "instructions": "¿Es sobre facturación?"},
    "tono": {
      "type": "choice",
      "instructions": "¿Qué tono tiene?",
      "criteria": {"molesto": "Queja", "tranquilo": "Neutro"}
    },
    "urgencia": {
      "type": "score",
      "criteria": ["Puede esperar", "Esta semana", "Hoy"]
    }
  }
}
```

- `model`: a string with non-blank text. It is forwarded exactly as written,
  spaces included, and the response names the model that actually answered.
- `state`: the content the questions refer to: a string, an object or an array.
- `questions`: an object with at least one named question. The answer of each
  question comes back under the same name.
- `instructions` is optional in every family and accepts a string, an object,
  an array or null.
- `noul` needs only `type`. Its optional `criteria` is null or an object whose
  optional `true` and `false` members accept a string, an object, an array or
  null: `{}`, one side only, or both.
- `choice` needs `criteria`: an object with 1 to 255 entries, each a string, an
  object, an array or null.
- `score` needs `criteria`: an ordered array of 1 to 10 levels, each a string,
  an object or an array, never null.

Unknown members are forwarded as they came, but nothing in the body can change
where the call goes, which credential it uses, its proxy, its deadline or a
price: those are fixed by the server.

Since the values travel unchanged, the body must be one that can be written back
as JSON: `NaN`, `Infinity`, an overflowing number such as `1e999`, a string with
a lone surrogate, or more than 128 nested objects and arrays (the body itself
included) is a `422`. A TypeSafe answer with any of these is a `502`.

## The answer

```json
{
  "model": "jev-latest",
  "answers": {
    "billing": {"type": "noul", "noul": 0.98},
    "tono": {
      "type": "choice", "choice": "molesto", "confidence": 0.7,
      "probabilities": {"molesto": 0.8, "tranquilo": 0.2}
    },
    "urgencia": {
      "type": "score", "score": 1.7, "confidence": 0.55,
      "legend": {"0": "Puede esperar", "1": "Esta semana", "2": "Hoy"},
      "probabilities": {"0": 0.1, "1": 0.1, "2": 0.8}
    }
  },
  "usage": {"input_tokens": 120, "output_tokens": 12}
}
```

A 200 is returned only when the body corresponds to the request: `model` is a
string, `usage` carries integer `input_tokens` and `output_tokens` (a boolean is
not an integer), the `answers` keys are exactly the request's question names,
and each answer is of its question's family with the family's required members.
A `choice` names one of the requested criteria and its probabilities are keyed
by them; a `score` legend and probabilities use the string indices of the
criteria, and the legend values are the criteria in order.

Nothing is recomputed: the confidence, the probabilities and the score are the
model's, and a sum that does not add up to one is still shown as it came. The
response you receive is the original decoded value, unknown members included.

## Errors

| Case | Status | Body |
|---|---|---|
| Body over 32 MiB | `413` | the server's existing body-cap detail |
| Missing or wrong credential, foreign client | `401` / `403` | the server's existing auth detail |
| Approval credential outside its routes | `403` | the server's existing scope detail |
| Invalid JSON or schema | `422` | `detail` with the reasons |
| `TYPESAFE_API_KEY` missing, blank or not printable ASCII | `500` | `{"detail":"TYPESAFE_API_KEY is not configured"}` |
| Network, timeout, oversize, invalid UTF-8/JSON, redirect, non-200 2xx, unlisted status, malformed success | `502` | `{"detail":"TypeSafe transport or invalid response"}` |
| Upstream `400`, `401`, `402`, `403`, `422`, `429`, `500` | the same status | `{"detail":"TypeSafe upstream error (HTTP <status>)"}` |

A `429` copies the upstream `Retry-After` unchanged when it is present. No
upstream error body and no exception text is ever returned.

## The key and the bounds

`TYPESAFE_API_KEY` is the only credential source, read from the environment of
the server; the protected store of the product loads its keys there at startup
(`mag doctor` says where it lives). It never goes in the URL, the body, a log or
an error, and a missing, blank or unsendable one (anything but printable ASCII)
is refused before anything is opened.

The exchange has one fixed destination (`https://api.typesafe.ai/v1/systemone`),
no environment proxy (`trust_env=False`), no redirects, one 30-second
monotonic wall for DNS, connection, sending, headers and the whole body, and a
2 MiB cap on the response read in pieces and refused before parsing when it is
exceeded. The answer is requested with `Accept-Encoding: identity`, so the cap
counts the bytes that arrive; a `200` with any other `Content-Encoding` is a
`502`.

The wall is what you wait: at 30 seconds the request answers `502` and the
connection is closed, however slowly the other side is talking. A step that
cannot be interrupted (resolving the name, the TLS handshake) finishes in the
background and then sends nothing.

## Counting

One answered decision adds one line to the same accounting `/v1` uses
(`GET /api/uso/v1`): profile `systemone`, the response's model, and
`Usage(prompt_tokens=input_tokens, completion_tokens=output_tokens)` built
directly, so a real `0/0` is counted as zero. It carries no price
(`precio=None`): no price table exists in this repo, and one is not inferred
from a model name. A failed request is never counted.

## Where it lives

- `src/multiagentg/domain/systemone.py`: the request and answer contracts.
- `src/multiagentg/infrastructure/systemone.py`: the bounded TypeSafe exchange.
- `src/multiagentg/infrastructure/agent_server/systemone_route.py`: the route,
  its auth, its error mapping and its one ledger line.
- `tests/multiagentg/test_systemone.py`, `test_systemone_route.py`: the
  contract, the fake transport and the mounted route.
