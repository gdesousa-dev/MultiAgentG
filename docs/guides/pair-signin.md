# Pair-style sign-in: one link, one use, five minutes, this machine

`mag pair` gives a client that is born after the server —a browser that opens a
report a conversation produced— a way in that is not a copy of the session
token. The private channel (P-075, `infrastructure/canal_token.py`) carries the
token once, from whoever launches the server to the server, and stops existing
after that read; a later client has no launcher of its own and no way to read
that pipe. So the door this opens is not the token: it is a one-time,
five-minute, loopback-only link to the credential the server already holds.

## What you do

```
mag pair                       # the same server as `mag server`, plus a link
MultiAgentG server en http://127.0.0.1:8082 (auth activa, vendor=sí, ...)
  epoch=... cursor=... db=...
  enlace de emparejamiento (un solo uso, caduca en 5 minutos):
    http://127.0.0.1:8082/pair/BA8babEweTdaY3KoXPDjyb-alxzUGq2Z
    ábrelo en esta máquina; no hay codificador de QR vendido, así que el
    enlace se imprime como texto.
```

`mag server --pair` prints the same link and starts the same server. Nothing
else changes: same bind (127.0.0.1 always), same auth, same state directory,
same channel for the session token.

Open the link from this machine, in a browser. The link is spent by that first
open: a second one is refused with `410`. After five minutes it is refused with
`410` as well, and a code that never existed with `404`. From an address that
is not this machine's it is refused with `403`, before the code is read.

## What the browser gets, and what it does not

The cookie the vendored server already mints for the workspace files
(`vendor/openhands/agent_server/auth_router.py:84-99`), with the attributes our
own layer already hardens (`infrastructure/agent_server/cookie_workspace.py`):
`oh_workspace_session_key`, `HttpOnly`, `SameSite=Lax`, `Max-Age` of one day
and `Path=/api/conversations`. With it, a browser reads the reports, plots and
PDFs a conversation produces —the surface the canvas embeds in `<iframe src>`
and `<img src>`— without the session key in a header.

The token is never in the page (the page has no script), never in the URL, and
never in a log: it travels in a `Set-Cookie` header, and its value is the one
the private channel delivered. There is no second credential and no second
channel.

What the cookie does **not** cover is the rest of the canvas's own `/api/*`
surface: that one authenticates with the `X-Session-API-Key` header, which is
the vendored canvas's design and is unchanged here. A terminal client
(`mag tui`) or an external OpenAI-compatible client keeps getting the key the
way it always did —the private channel, or `MAG_AUTH_TOKEN` in compatibility
with a hand-made launcher (P-075).

## The QR is not rendered, and why

No QR encoder is vendored: not in `pyproject.toml`, not in `uv.lock`, not in the
vendored tree. Adding one is a dependency decision that belongs to the owner
(P-035: every range carries its ceiling, and a new package is a decision, not a
detail of a fix). So the link is printed as text, which is exactly what a QR
would encode. When a QR is wanted, the change is one function and one
dependency; the route, the expiry and the loopback check do not move.

## Why loopback and nothing else

The public bind is a separate owner decision (B-38) and it is not taken here.
No bind outside 127.0.0.1 exists in this product
(`infrastructure/agent_server/agent_server.py:resolve_bind_host`), so a pairing
link has nothing to reach from outside: the check that refuses a foreign caller
is the same one every route applies first —client, `Host` and `Origin`
(`infrastructure/api/security.py`, P-059)— and it runs before the code is even
compared.

## Where the decision lives

| What | Where |
| --- | --- |
| The link, its one use and its five minutes | `infrastructure/agent_server/emparejamiento.py` |
| The route that redeems it | `registrar_rutas`, same file |
| Mounting it, only when asked | `agent_server._registrar_emparejamiento` |
| The subcommand that asks for it | `presentation/cli.py` (`pair` and `server --pair`) |
| The proof | `tests/multiagentg/test_emparejamiento.py` |