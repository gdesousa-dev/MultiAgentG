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
  [the QR of that same URL, as terminal text]
    http://127.0.0.1:8082/pair/BA8babEweTdaY3KoXPDjyb-alxzUGq2Z
    escanea el QR o abre el enlace en esta máquina.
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

## The QR, and what it encodes

The link is drawn as a terminal QR before the text: `qrcode` 8.2 (pinned in
`pyproject.toml` and `uv.lock`) with automatic fit, its default medium error
correction and a four-module quiet zone. The payload is exactly the issued URL
and nothing else. The pairing code in it is a one-time secret, so share the
drawing no more than you would share the link; no session or approval token
enters it.

- On a plain stream (a pipe, a file, CI output) the text uses half blocks
  (U+2580, U+2584, U+2588) and the quiet zone is U+00A0; it carries no ANSI
  escape.
- On an interactive terminal the library's inverted TTY form is used instead.
- A stream that cannot encode those characters (a legacy console code page)
  falls back: the CLI closes the row the drawing left half written (resetting
  the colours first on a terminal), writes exactly `Aviso: QR no disponible; se
  conserva el enlace textual.` and then the textual URL with the open
  instruction. Encoder and stream failures are contained there, so the server
  still starts and the link can still be redeemed; a stream where every write
  fails simply receives nothing more.

The drawing is proven independently: `tests/fixtures/pair-qr/matrix.json` is
the only matrix artifact, the Python test regenerates it through the production
helper, and `vendor/agent-canvas/src/fixtures/pair-qr/pair-qr.test.ts` reads
that same file, expands each module to an 8x8 RGBA block and decodes it with
the dev-only `jsqr` 1.4.0, asserting the exact URL. Neither dependency brings a
camera or a second pairing flow.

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
| The QR drawing and its fallback | `infrastructure/agent_server/pair_qr.py` |
| The independent decode of the matrix | `vendor/agent-canvas/src/fixtures/pair-qr/pair-qr.test.ts`, over `tests/fixtures/pair-qr/matrix.json` |
| Mounting it, only when asked | `agent_server._registrar_emparejamiento` |
| The subcommand that asks for it | `presentation/cli.py` (`pair` and `server --pair`) |
| The proof | `tests/multiagentg/test_emparejamiento.py` and `tests/multiagentg/test_pair_qr.py` |