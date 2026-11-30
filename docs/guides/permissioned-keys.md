# Permissioned API keys: scopes, budget, expiry and revocation

The session token of the server is one credential of full reach, and it travels
once, from whoever launches the server to the server, on a pipe
(`infrastructure/canal_token.py`, P-075). A **permissioned key** is a second
kind of credential and not a copy of the first: it is minted by the owner, it
is strictly *smaller* than the session token, and it dies on its own —by
revocation or by date— without touching the session token, the channel or the
server that issued both.

Where the value lives is the first thing to know: **nowhere**. Creating a key
prints it once; the registry keeps its fingerprint, so a lost key is revoked
and replaced, never recovered.

## Creating one

```
mag claves crear lector                                  # read-only
mag claves crear lector --scope restricted \
    --ruta /v1/chat/completions --metodo POST            # what it may write
mag claves crear lector --presupuesto 5.0 --caduca 2027-01-31
mag claves list
mag claves revocar lector
```

`--state-dir` points at the state folder to use; without it, the product's own.

The value is printed **once**, at creation, and it is never an argument:
`mag claves` mints it with `secrets`, so a key never appears in the command
line of any process (P-092, the same reason the session token travels by the
private channel and `mag cerebro auth add` reads its credential from the
standard input).

## The two scopes

| Scope | What it covers | Refused with |
|---|---|---|
| `read-only` | every route of the server, with the methods that read (`GET`, `HEAD`, `OPTIONS`) | 403 for scope on anything that writes |
| `restricted` | only the routes it names (`--ruta`, repeatable), with the methods it names there (`--metodo`, repeatable; the reading ones when none) | 403 for scope anywhere else |

A restricted key **without** a route cannot be created: a key that covers
nothing is not a permission, it is a mistake. A read-only key ignores the
methods it declares —the rule is the scope, not the configuration.

Both are still loopback: a foreign client, `Host` or `Origin` is refused with a
403 the same way the session token is (P-059), and a request with no
credential is still a 401, never a 404 (P-114).

## Budget and expiry

Two more declarations, both optional:

- `--presupuesto USD`: what the key may spend in one **UTC month**. The money
  is the money the one accounting counts
  (`infrastructure/agent_server/uso_v1.py`, B-34/B-36) —there is no second
  counter— and the cap is read from the same `[presupuesto]` policy, with the
  key's own number replacing `monthly_user` while the key is the one spending.
  A key that declares none simply has no cap of its own. The 429 and its
  `Retry-After` are the ones the monthly budget always answered with.
- `--caduca FECHA`: the instant after which the key is dead. An ISO date
  (`2027-01-31`) or an ISO date and time; a naive time is read as UTC. A key
  with no date does not expire.

Because the cap is per key, what one key spends shows up in `/api/uso/v1`
attributed to that key's name, and it does not fill —or empty— the bucket of
the session token's identity.

## Revocation

`mag claves revocar lector` writes one field and answers nothing else. The
effect is on the **next request**, with the server still running: the registry
is read per request, so there is no cached copy of who is alive, nothing to
invalidate and no restart that has to happen first.

A revoked key is answered exactly like an unknown one —401— so a revoked key
cannot be told apart from one that never existed.

## Where it is checked, and what is not built twice

The gate this product already had decides it: `infrastructure/api/aprobacion.py`
is the precedent of a credential that is not the session token and is only
admitted on its own routes, and `infrastructure/api/security.py` is the
loopback rule every surface shares. `infrastructure/agent_server/puerta_de_claves.py`
reads the credential the way the approval credential is read, applies that
loopback rule, and answers a `SecurityError` with the status the gate already
answers; the mount decides it in its two checks —the ASGI middleware that runs
before the body and the check inside the handler— and leaves the key in the
request's state, which is what `/v1` reads to know whose money a call spends.

What is NOT here: a second registry (the key lives in `claves.toml` of the
state folder, next to `cuentas.toml`), a second accounting (it is `UsoV1`), a
second path to the disk, and any place that holds the value.