"""The approval credential of the confirmation tray and the modes (P-075).

Layer: infrastructure, and pure: it decides from a header, a path and two
credentials, so the same decision is made by the routes, by the middleware that
runs before them and by the tests, without a server.

The owner's decision of 2026-11-07 asks for a credential that is not the session
token, used by `/api/confirmaciones` and `/api/modos`, bound to this instance,
of minimum scope, never reused between starts and dead when the server closes.
`agent_server.create_app` mints it per start and keeps it in `app.state`, so it
is never written anywhere and its life is that of the process; the shutdown
handler forgets it and the routes read it from the state at request time, so
nothing outlives the server that issued it.

Minimum scope is the other half: this credential is admitted on the approval
routes and refused everywhere else. It does not replace the session token,
which keeps working on every route exactly as before.
"""

import secrets

from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
    como_bytes,
    require_loopback_admin,
)

#: The header this credential may travel in, beside `Authorization: Bearer`.
HEADER = "X-MAG-Approval-Key"

#: The route prefixes this credential is admitted on. `/api/modos` changes the
#: agent and permission modes; `/api/confirmaciones` is the tray that approves
#: what the execution gate stopped (P-044).
ROUTES = ("/api/confirmaciones", "/api/modos")

#: What a request is answered when this credential is used outside its routes.
SCOPE_MESSAGE = (
    "the approval credential only covers the confirmation tray and the modes"
)

SESSION = "session"
APPROVAL = "approval"
OUT_OF_SCOPE = "approval-out-of-scope"


def credential(headers) -> str | None:
    """The credential a request presents, from any of the three headers."""
    auth = headers.get("authorization")
    if auth:
        parts = auth.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip() or None
        return None
    for name in ("x-session-api-key", HEADER.lower()):
        valor = headers.get(name)
        if valor and valor.strip():
            return valor.strip()
    return None


def is_approval_route(path: str) -> bool:
    """Is `path` one of the routes the approval credential covers?"""
    ruta = path.rstrip("/") or "/"
    return any(ruta == prefijo or ruta.startswith(f"{prefijo}/") for prefijo in ROUTES)


def verdict(
    presented: str | None, path: str, session: str, approval: str | None
) -> str:
    """Which credential a request presented, without raising.

    `SESSION` when it is the general token; `APPROVAL` when it is the approval
    one on one of its own routes; `OUT_OF_SCOPE` when it is the approval one
    anywhere else, which is still that credential, so the answer is a refusal
    for scope and not a wrong token; and an empty string when it is neither.
    """
    if presented is None:
        return ""
    if _equal(presented, session):
        return SESSION
    if approval and _equal(presented, approval):
        return APPROVAL if is_approval_route(path) else OUT_OF_SCOPE
    return ""


def authorize(
    presented: str | None,
    path: str,
    client_host: str | None,
    host_header: str | None,
    origin_header: str | None,
    session: str,
    approval: str | None,
) -> str:
    """What authorizes this request — `SESSION` or `APPROVAL` — or a 401/403.

    The session token keeps needing loopback plus Bearer, as always. The
    approval credential needs loopback too — it is not a free pass for a foreign
    origin — and is admitted only on its own routes.
    """
    veredicto = verdict(presented, path, session, approval)
    if veredicto == APPROVAL:
        require_loopback_admin(client_host, host_header, origin_header)
        return APPROVAL
    if veredicto == SESSION:
        check_request_security(
            client_host,
            host_header,
            origin_header,
            f"Bearer {presented}" if presented else None,
            session,
        )
        return SESSION
    require_loopback_admin(client_host, host_header, origin_header)
    raise SecurityError(
        403 if veredicto == OUT_OF_SCOPE else 401,
        SCOPE_MESSAGE if veredicto == OUT_OF_SCOPE else _missing_or_invalid(presented),
    )


def authorize_request(request, session: str, approval: str | None) -> str:
    """`authorize` over a FastAPI request: what authorized it, or a 401/403."""
    return authorize(
        credential(request.headers),
        request.url.path,
        request.client.host if request.client else None,
        request.headers.get("host"),
        request.headers.get("origin"),
        session,
        approval,
    )


def _missing_or_invalid(presented: str | None) -> str:
    if presented is None:
        return "Missing Authorization header"
    return "Invalid token"


def _equal(uno: str, otro: str) -> bool:
    """Constant time, in bytes: a non-ASCII header must not raise (see `como_bytes`)."""
    return secrets.compare_digest(como_bytes(uno), como_bytes(otro))
