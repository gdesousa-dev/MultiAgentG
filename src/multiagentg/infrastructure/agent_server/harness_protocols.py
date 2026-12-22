"""The local harness protocols behind /brain/v1 (spec 039, infrastructure).

What lives here: the one session-affinity contract all three protocols share
(R5), and -- from the protocol tasks on -- the bounded translations between
each harness wire format and the brain pipeline's message/tool model. What
does not live here: the execution pipeline itself (`brain_gateway.py`), the
routes (`agent_server.py`) or any upstream call.
"""

import re

#: The session headers, in precedence order (R5). `x-opencode-session` is the
#: explicit common one (Hermes configures it; Pi's `opencode` provider emits
#: it natively), then Claude Code's, then Codex's stable thread id and its
#: session id. `x-client-request-id` is deliberately absent: it duplicates
#: Codex's thread id and is not a separate identity.
SESSION_HEADERS = (
    "x-opencode-session",
    "x-claude-code-session-id",
    "thread-id",
    "session-id",
)

#: 8-128 ASCII letters, digits, `_` or `-` (R5). Nothing else: the value is an
#: opaque affinity token, not free text.
SESSION_VALUE = re.compile(r"[A-Za-z0-9_-]{8,128}\Z")


class InvalidSessionId(ValueError):
    """The selected session header carries a value outside the contract.

    Its message never repeats the value: the session id is opaque affinity
    data, and a refusal is not a place to echo it.
    """


def session_from_headers(headers) -> str | None:
    """The selected session id of this request, or None when none came.

    Case-insensitive header names, the documented precedence, and the first
    present header decides: when it is invalid the request is refused, never
    silently re-read from the next one. The value is returned untouched --
    it is opaque -- and None means no header arrived, which is not an error
    and never becomes an invented id.
    """
    valores = {}
    for clave, valor in headers.items():
        valores.setdefault(str(clave).lower(), valor)
    for nombre in SESSION_HEADERS:
        valor = valores.get(nombre)
        if valor is None:
            continue
        if not isinstance(valor, str) or not SESSION_VALUE.fullmatch(valor):
            raise InvalidSessionId(
                f"la cabecera de sesión {nombre!r} no es válida: "
                "se aceptan de 8 a 128 letras ASCII, dígitos, '_' o '-'"
            )
        return valor
    return None
