"""The vendored server's workspace-session cookie, hardened in our own layer (P-060).

`vendor/openhands/agent_server/auth_router.py:29,84-99` mints
`oh_workspace_session_key` with the session API key as its value, a `Max-Age` of
ten years and `SameSite=None; Secure; Partitioned`. That same key authenticates
every vendored `/api/*` route, so a cookie that keeps it for a decade — and that
a foreign web page can make the browser send on cross-site requests — is more
exposure than the workspace static router needs: with CORS already closed
(P-022) nobody reads the answers, but a blind GET carrying the cookie still gets
in.

The cookie is honoured in exactly one place: the workspace static router,
`/api/conversations/{id}/workspace/*`
(`vendor/openhands/agent_server/dependencies.py:39-60`), which is what the
canvas embeds in `<iframe src>` and `<img src>`. Those requests are same-origin
with the server that mints the cookie, so the cross-site attributes buy nothing
and cost the credential's whole lifetime.

What the rewrite does, following the owner's decision of 2026-11-07 (P-060):

- `SameSite=Lax`: the embedded files are same-site, and Lax is not sent on
  cross-site subresource requests.
- `HttpOnly`: kept (the vendored server already sets it), so nothing inside a
  workspace HTML file can read the key back.
- `Max-Age` bounded by `COOKIE_MAX_AGE_S`, a working session of the window.
- `Secure` only when the browser will store it (`secure_transport`).
- `Path` stays as the vendored server scopes it (`/api/conversations`): the
  cookie is accepted by that router alone, so widening it to `/` would only
  send the key with every other request to the origin. The owner's row names
  `Path=/` as a starting point, not an instruction; the narrow scope is the
  hardening, so it is kept and the reason is recorded here.
- `Partitioned` is dropped: it only means anything next to `SameSite=None`.
- The deletion cookie of `DELETE /api/auth/workspace-session` stays a deletion
  (empty value, `Max-Age=0`) and keeps the mint's attributes: a `Secure` cookie
  is not dropped by a deletion that lacks `Secure`, so both halves of the pair
  are rewritten with the same rule.

Layer: infrastructure — it lives with the mount of the vendored server. It does
not import the vendor, so it is tested without it; the probe that reads the real
header of `POST /api/auth/workspace-session` is
`tests/multiagentg/test_workspace_cookie.py`.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: The name the vendored server gives the cookie
#: (`vendor/openhands/agent_server/dependencies.py:16`).
WORKSPACE_SESSION_COOKIE = "oh_workspace_session_key"
#: The credential in the cookie is the session API key, so its lifetime is the
#: exposure of a copy that leaves the browser jar. One day is a working session
#: of the desktop window — the canvas mints the cookie once per conversation and
#: keeps it (`use-workspace-session.ts`, `staleTime: Infinity`), so a shorter
#: value would break the embedded workspace files until a reload — and it is
#: 1/3650 of what the vendored server sends, which is a bare number (ten years)
#: in the vendor's file.
COOKIE_MAX_AGE_S = 24 * 60 * 60
#: Lax, not None: the workspace files are embedded same-origin.
COOKIE_SAMESITE = "lax"
#: Hostnames browsers treat as secure contexts over plain HTTP (WHATWG Secure
#: Contexts), the same list the vendored server uses for the same purpose.
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# The cookie is identified by name: it is the only one these two vendored
# endpoints issue, and its value has no readable marker of intent (a mint and a
# deletion share the name).
OWNED_ATTRIBUTES = ("max-age", "samesite", "httponly", "secure")
DROPPED_ATTRIBUTES = ("partitioned",)


def _header(scope: Scope, name: str) -> str:
    wanted = name.encode("latin-1")
    for key, value in scope.get("headers", ()):
        if key.lower() == wanted:
            return value.decode("latin-1")
    return ""


def _host_of(scope: Scope) -> str:
    """The origin the browser addressed, without its port.

    The `Host` header is what the browser used, which is what decides whether a
    `Secure` cookie is stored; the address the server bound is the fallback for
    a request that carries none.
    """
    host = _header(scope, "host")
    if not host:
        server = scope.get("server")
        host = server[0] if server else ""
    if host.startswith("["):
        # IPv6 literal, bracketed, optionally followed by the port.
        host = host.partition("]")[0].lstrip("[")
    else:
        host = host.split(":", 1)[0]
    return host.strip().lower()


def secure_transport(scope: Scope) -> bool:
    """Whether the browser will store a `Secure` cookie for this request.

    True for HTTPS and for the loopback hosts browsers treat as secure contexts
    even over plain HTTP — which is every origin `mag server` serves, because the
    web server binds 127.0.0.1 (`agent_server.py`). It is not a "when we feel
    like it" flag: on an origin that is neither, a `Secure` cookie is dropped by
    the browser and the workspace files stop loading.

    `X-Forwarded-Proto` is deliberately not trusted, unlike the vendored
    server's own check (`auth_router.py:42-64`): nothing of ours terminates TLS
    in front of a loopback bind, so the header would be client-controlled.
    Believing it would add `Secure` to a cookie served over plain HTTP to an
    origin that is not a secure context — the browser drops it, and the real
    transport stays plain HTTP, so there is nothing gained.
    """
    if scope.get("scheme") == "https":
        return True
    return _host_of(scope) in LOOPBACK_HOSTS


def _parse(raw: str) -> tuple[str, str, list[tuple[str, str | None]]]:
    """Splits a `Set-Cookie` value into its pair and its attributes.

    Attributes are kept as written — cookie attribute names are
    case-insensitive, and a `Path=/api/conversations` the vendor spelled is
    re-emitted spelled the same way — with their lower-case name for the
    comparisons this module makes.
    """
    parts = [part.strip() for part in raw.split(";")]
    name, _, value = parts[0].partition("=")
    attributes: list[tuple[str, str | None]] = []
    for part in parts[1:]:
        if not part:
            continue
        key, separator, attribute_value = part.partition("=")
        attributes.append((key.strip(), attribute_value.strip() if separator else None))
    return name.strip(), value, attributes


def _render(name: str, value: str, attributes: list[tuple[str, str | None]]) -> str:
    pieces = [name + "=" + value]
    pieces.extend(
        key if attribute is None else key + "=" + attribute
        for key, attribute in attributes
    )
    return "; ".join(pieces)


def _declared(attributes: list[tuple[str, str | None]], wanted: str) -> str | None:
    """The value of one attribute, by its case-insensitive name."""
    for key, value in attributes:
        if key.lower() == wanted:
            return value
    return None


def _is_deletion(value: str, attributes: list[tuple[str, str | None]]) -> bool:
    """Whether this `Set-Cookie` is the browser's instruction to drop the jar.

    The vendored `DELETE /api/auth/workspace-session` sends an empty value with
    `Max-Age=0`; either signal means "delete", and a deletion must stay a
    deletion: giving it our lifetime keeps a dead cookie in the jar for a day.
    The empty value arrives quoted (`oh_workspace_session_key=""`): that is how
    the ASGI layer serialises an empty cookie value, and it is not a value.
    """
    if value.strip('"') == "":
        return True
    declared = _declared(attributes, "max-age")
    if declared is None:
        return False
    try:
        return int(declared) <= 0
    except ValueError:
        return False


def harden_set_cookie(raw: str, *, secure: bool) -> str:
    """One `Set-Cookie` value rewritten; anything else comes back identical."""
    name, value, attributes = _parse(raw)
    if name != WORKSPACE_SESSION_COOKIE:
        return raw
    # Everything the vendor scoped stays, spelled the same; what we own is
    # re-emitted, and `Partitioned` goes away.
    kept: list[tuple[str, str | None]] = [
        (key, attribute)
        for key, attribute in attributes
        if key.lower() not in OWNED_ATTRIBUTES and key.lower() not in DROPPED_ATTRIBUTES
    ]
    declared_age = _declared(attributes, "max-age")
    if _is_deletion(value, attributes):
        kept.append(("Max-Age", declared_age or "0"))
    else:
        kept.append(("Max-Age", str(COOKIE_MAX_AGE_S)))
    kept.append(("SameSite", COOKIE_SAMESITE))
    kept.append(("HttpOnly", None))
    if secure:
        kept.append(("Secure", None))
    return _render(name, value, kept)


class HardenedWorkspaceCookie:
    """ASGI middleware: harden the workspace cookie on its way out.

    Mounted where the vendored server's own CORS policy is mounted
    (`create_app`), with the same style: no vendor import, no route knowledge,
    every `Set-Cookie` of the response read by name and rewritten where it is
    ours.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        secure = secure_transport(scope)

        async def send_rewritten(message: Message) -> None:
            if message["type"] == "http.response.start":
                rewritten = []
                for key, value in message["headers"]:
                    if key.lower() == b"set-cookie":
                        raw = value.decode("latin-1")
                        value = harden_set_cookie(raw, secure=secure).encode("latin-1")
                    rewritten.append((key, value))
                message["headers"] = rewritten
            await send(message)

        await self.app(scope, receive, send_rewritten)
