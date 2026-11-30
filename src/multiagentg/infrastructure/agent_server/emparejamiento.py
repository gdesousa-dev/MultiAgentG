"""Pair-style sign-in: the one-time, five-minute, loopback link (B-37).

The parity row of the private token channel keeps the session token out of
disk, the state's `.env`, the environment, argv, page-visible scripts and logs
(P-075): it travels once, on a pipe, from whoever launches the server to the
server (`infrastructure/canal_token.py`), and the channel stops existing after
that read. A client that is born later on the same machine —a browser that
opens a workspace HTML report— has no launcher of its own and no way to read
that pipe, so the only thing it could be handed is a copy of the token, which
is precisely what the decision forbids.

What this module adds is neither a copy of the token nor a second credential.
It is a door to the credential this server already holds. The launcher asks for
one link, the server mints one code, the link is printed on the terminal that
started the server, and it dies five minutes later. Whoever opens it from this
machine —and only from this machine— is signed in with the session credential
the private channel delivered, in the only form this product gives to a
browser: the cookie the vendored server mints for the workspace files
(`vendor/openhands/agent_server/auth_router.py:84-99`), with the same value and
the attributes our own layer already hardens (`cookie_workspace.py`). Nothing
of the token reaches the page, the URL or a log: it goes into a `Set-Cookie`
header, `HttpOnly`, scoped to the workspace router, and the page carries no
script.

Three properties, one per row of the audit:

- one-time. One live link; issuing again drops the previous one, and a
  redeemed link stays spent (`canjear`).
- five minutes. `VIDA_S`, measured with `time.monotonic` so a suspended
  machine does not shorten a link, and never written anywhere.
- loopback only. The route refuses a client, `Host` or `Origin` that is not
  this machine's, with the one function that already decides what a local
  client is (`infrastructure/api/security.py`, P-059). No bind outside
  127.0.0.1 exists —B-38, the public bind, is still the owner's decision— so
  there is nothing here to reach from outside and nothing to tunnel through.

No QR is rendered here: no encoder is vendored —checked in `pyproject.toml`, in
`uv.lock` and in the vendored tree— and adding one is a dependency decision
that belongs to the owner (P-035), not a detail of this fix. What the launcher
prints is what a QR would encode: the URL, alone, so that the text on the
terminal never carries the token.
"""

import secrets
import threading
import time
from dataclasses import dataclass

from multiagentg.infrastructure.api.security import como_bytes

#: How long a link lives, in seconds: the row's five minutes.
VIDA_S = 300.0

#: The path the link lives under.
RUTA = "/pair"

#: The characters of one code: `secrets.token_urlsafe(24)` writes exactly this
#: many, and the alphabet is public —what is secret is the content.
CODIGO_CARACTERES = 32

#: The verdicts of `canjear`. Only `VALIDO` spends the link; the rest leave it
#: as it was, so a refused reuse is not a second chance.
VALIDO = "valid"
GASTADO = "spent"
CADUCADO = "expired"
DESCONOCIDO = "unknown"

#: The cookie the browser is signed in with. The name, the value's origin and
#: the scope are the vendored server's own (`auth_router.py:33,84-99`); the
#: attributes are the ones our layer already hardens (`cookie_workspace.py`).
COOKIE_DEL_ESPACIO = "oh_workspace_session_key"
RUTA_DEL_COOKIE = "/api/conversations"

#: The page a redeemed link answers: static, without a script, and without the
#: token in any form. It says what was done and nothing else.
PAGINA = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    "<title>MultiAgentG pairing</title></head><body>"
    "<h1>This browser can read this server's workspace files</h1>"
    "<p>The pairing link was spent: opening it again is refused.</p>"
    "<p>The reports, plots and PDFs a conversation produces are readable from "
    "this browser now. The rest of the interface still asks for its session "
    "key, as it always did.</p>"
    "</body></html>"
)


@dataclass(slots=True)
class Enlace:
    """One live pairing link: its code, its URL and the instant it dies."""

    codigo: str
    url: str
    caduca_en: float
    gastado: bool = False


class Emparejamiento:
    """The live link of one server: one at a time, spent once, dead at five.

    In memory only: the link is born with the process that serves it and dies
    with it, so nothing of it reaches the disk the state lives on.
    """

    def __init__(self, vida_s: float = VIDA_S) -> None:
        self._vida_s = float(vida_s)
        self._cerrojo = threading.Lock()
        self._enlace: Enlace | None = None

    def emitir(self, base_url: str) -> Enlace:
        """A fresh link, replacing any live one: issuing again kills the old."""
        codigo = secrets.token_urlsafe(CODIGO_CARACTERES * 3 // 4)
        enlace = Enlace(
            codigo=codigo,
            url=_url(base_url, codigo),
            caduca_en=time.monotonic() + self._vida_s,
        )
        with self._cerrojo:
            self._enlace = enlace
        return enlace

    def enlace(self) -> Enlace | None:
        """The live link, or `None` when there is none left to open."""
        with self._cerrojo:
            enlace = self._enlace
            if enlace is None:
                return None
            if self._sin_vida(enlace):
                self._enlace = None
                return None
            return enlace

    def canjear(self, codigo: str) -> str:
        """The verdict on `codigo`, spending the link when it is the live one.

        The comparison is in constant time, like every other comparison of a
        credential in this product (`guardia.ClavesDeSesion`,
        `aprobacion._equal`): the alphabet and the length of a code are public,
        its content is not.
        """
        with self._cerrojo:
            enlace = self._enlace
            if enlace is None:
                return DESCONOCIDO
            # The code first, and then what is said about it: a wrong code is
            # unknown whether or not a link was spent, so the answer cannot be
            # used to tell a caller that this server has already redeemed one.
            if not secrets.compare_digest(
                como_bytes(codigo), como_bytes(enlace.codigo)
            ):
                return DESCONOCIDO
            if enlace.gastado:
                return GASTADO
            if self._sin_vida(enlace):
                self._enlace = None
                return CADUCADO
            enlace.gastado = True
            return VALIDO

    def _sin_vida(self, enlace: Enlace) -> bool:
        """Already spent, or past its deadline: either way it opens nothing."""
        return enlace.gastado or time.monotonic() >= enlace.caduca_en


def registrar_rutas(app, token: str, emparejamiento: Emparejamiento) -> None:
    """`GET /pair/{codigo}`: the door the launcher's link opens (B-37).

    No credential of its own, and that is the point: the link IS the
    credential, and it is single-use and short-lived. What protects the route
    is the same loopback check every other route of this product applies
    first —client, `Host` and `Origin`— so a request that does not come from
    this machine is refused before the code is even read.
    """
    from fastapi import HTTPException, Request, Response
    from fastapi.responses import HTMLResponse

    from multiagentg.infrastructure.agent_server import cookie_workspace
    from multiagentg.infrastructure.api.security import (
        SecurityError,
        require_loopback_admin,
    )

    @app.get(RUTA + "/{codigo}")
    async def canjear_enlace(request: Request, codigo: str) -> Response:
        try:
            require_loopback_admin(
                request.client.host if request.client else None,
                request.headers.get("host"),
                request.headers.get("origin"),
            )
        except SecurityError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail) from e
        veredicto = emparejamiento.canjear(codigo)
        if veredicto == VALIDO:
            respuesta = HTMLResponse(PAGINA)
            # The same cookie the vendored server mints for the workspace
            # files, with the hardened attributes of our own layer: the value
            # is the token the private channel delivered, and it never appears
            # in the body, the URL or a log.
            respuesta.set_cookie(
                key=COOKIE_DEL_ESPACIO,
                value=token,
                max_age=cookie_workspace.COOKIE_MAX_AGE_S,
                path=RUTA_DEL_COOKIE,
                httponly=True,
                samesite=cookie_workspace.COOKIE_SAMESITE,
                secure=cookie_workspace.secure_transport(request.scope),
            )
            return respuesta
        raise HTTPException(
            status_code=404 if veredicto == DESCONOCIDO else 410,
            detail=_DETALLES[veredicto],
        )


#: What each refusal says. None of them carries a secret, and none of them
#: tells a caller whether a code it guessed was close.
_DETALLES = {
    GASTADO: "this pairing link was already used",
    CADUCADO: "this pairing link expired (they live five minutes)",
    DESCONOCIDO: "no such pairing link",
}


def lineas_del_enlace(enlace: Enlace) -> list[str]:
    """The link as the launcher's terminal writes it.

    The URL, and nothing else: what a QR would encode is this string, and the
    code never travels inside the session token's place. No encoder is vendored
    (see the module's docstring), so a terminal link is the honest
    representation rather than a drawing that is not a QR.
    """
    return [enlace.url]


def _url(base_url: str, codigo: str) -> str:
    """The URL of a code: the loopback authority of this server, plus the path."""
    return f"{base_url.rstrip('/')}{RUTA}/{codigo}"
