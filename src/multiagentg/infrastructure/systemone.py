"""The TypeSafe System One adapter: one fixed destination, one bounded exchange.

Capa: infrastructure (2). It is the only place that knows the provider's
address, reads its credential and opens a socket for a System One decision; the
domain module decides what a request and an answer may be, and the route turns
this module's failures into HTTP.

The exchange is bounded, and every bound is a decision:

- **one destination.** `URL` is written here, never built from the request: no
  member of the body can change where the call goes.
- **one credential.** `TYPESAFE_API_KEY` from the environment, and nothing
  else: a caller cannot pass a key, and a missing or blank one is refused
  before any client exists. The key only travels in the `Authorization`
  header: never in the URL, the body, a log or an error text.
- **the user's proxy is not the product's.** `trust_env=False`: an environment
  proxy does not see the request or the key.
- **no redirects.** `follow_redirects=False`: a redirect is an unlisted status
  and therefore a failed exchange, not a new destination.
- **one wall budget.** Thirty seconds cover DNS, connection, sending, headers
  and the whole body, measured with a monotonic clock. Each operation receives
  only what is left, and the stream is checked between reads, so a server that
  drips a byte every few seconds cannot reset the timeout read by read.
- **a bounded read.** The body is read in pieces and refused past 2 MiB before
  it is decoded or parsed: never an unbounded `read`, never a truncated body
  parsed as if it were whole.
- **nothing raw comes back.** Only the decoded JSON value of a 200 does; an
  error status is a typed failure with its status (and `Retry-After`), and the
  provider's error body is never read, so it can never be returned.
"""

import json
import os
import time
from collections.abc import Mapping

import httpx

#: The one destination of a System One decision.
URL = "https://api.typesafe.ai/v1/systemone"

#: The only credential source.
CLAVE_ENV = "TYPESAFE_API_KEY"

#: A response over this is refused, never truncated.
MAX_BYTES = 2 * 1024 * 1024

#: One wall budget for the whole exchange, in seconds.
PLAZO_S = 30.0

#: What is asked of the stream per read: the body is read incrementally.
LECTURA_BYTES = 65536

#: The smallest timeout handed to a socket: zero or less means "no timeout".
MINIMO_S = 0.001

#: The upstream statuses the product preserves; every other non-200 is a 502.
ESTADOS_CONSERVADOS = (400, 401, 402, 403, 422, 429, 500)

#: The clock of the wall budget. The tests replace it to prove the budget is
#: cumulative without waiting thirty seconds.
_RELOJ = time.monotonic


class SinClave(Exception):
    """No credential in the environment: nothing is opened."""


class TransporteFallido(Exception):
    """The exchange failed or its answer cannot be trusted: a 502 at the route."""


class ErrorUpstream(Exception):
    """An upstream status the product preserves, with its status and Retry-After."""

    def __init__(self, estado: int, retry_after: str | None = None) -> None:
        self.estado = estado
        self.retry_after = retry_after
        super().__init__(f"upstream answered HTTP {estado}")


class PlazoVencido(Exception):
    """The one wall budget ran out."""


class Plazo:
    """The one wall budget of an exchange, over an injectable monotonic clock."""

    def __init__(self, segundos: float, reloj=None) -> None:
        self._reloj = _RELOJ if reloj is None else reloj
        self._limite = self._reloj() + segundos

    def restante(self) -> float:
        """What is left of the budget, in seconds (never more than it started with)."""
        return self._limite - self._reloj()

    def comprobar(self) -> None:
        """Raise PlazoVencido once the budget is spent: nothing more is read."""
        if self.restante() <= 0:
            raise PlazoVencido("the 30-second wall budget is spent")


def _abrir_cliente_httpx(plazo: Plazo) -> httpx.Client:
    """The real client: no environment proxy, no redirects, the remaining budget.

    The timeout is per operation, which is all httpx offers; the budget as a
    whole is enforced by checking it between reads (`_leer_acotado`).
    """
    return httpx.Client(
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(max(plazo.restante(), MINIMO_S)),
    )


def enviar(peticion: dict) -> object:
    """Send one System One request and return the decoded JSON of its 200.

    Raises `SinClave` before opening anything, `ErrorUpstream` for the statuses
    the product preserves, and `TransporteFallido` for everything else: a
    network or timeout failure, an unlisted status, an oversized body, or one
    that is not strict UTF-8 JSON.
    """
    clave = os.environ.get(CLAVE_ENV, "")
    if not clave.strip():
        raise SinClave()
    plazo = Plazo(PLAZO_S)
    try:
        with (
            _abrir_cliente_httpx(plazo) as cliente,
            cliente.stream(
                "POST",
                URL,
                headers={
                    "Authorization": f"Bearer {clave.strip()}",
                    "Content-Type": "application/json",
                },
                content=json.dumps(peticion),
                timeout=httpx.Timeout(max(plazo.restante(), MINIMO_S)),
            ) as respuesta,
        ):
            plazo.comprobar()
            if respuesta.status_code != 200:
                raise _fallo_de_estado(respuesta.status_code, respuesta.headers)
            cuerpo = _leer_acotado(respuesta, plazo)
    except (httpx.HTTPError, OSError) as exc:
        raise TransporteFallido() from exc
    except PlazoVencido as exc:
        raise TransporteFallido() from exc
    return _json_de(cuerpo)


def _fallo_de_estado(estado: int, cabeceras: Mapping) -> Exception:
    """The typed failure of a non-200: preserved status or a transport failure."""
    if estado in ESTADOS_CONSERVADOS:
        return ErrorUpstream(estado, _cabecera(cabeceras, "retry-after"))
    return TransporteFallido()


def _cabecera(cabeceras: Mapping, nombre: str) -> str | None:
    """One header by its lower-case name, whatever case the response used."""
    for clave, valor in cabeceras.items():
        if clave.lower() == nombre:
            return valor
    return None


def _leer_acotado(respuesta, plazo: Plazo) -> bytes:
    """Read the body in pieces, inside the cap and inside the budget.

    Past `MAX_BYTES` it raises; the bytes already read are dropped, never
    parsed. The check between reads is the single budget: each piece may arrive
    after a slow drip, but their sum cannot pass the deadline.
    """
    partes: list[bytes] = []
    total = 0
    for trozo in respuesta.iter_bytes(LECTURA_BYTES):
        plazo.comprobar()
        total += len(trozo)
        if total > MAX_BYTES:
            raise TransporteFallido()
        partes.append(trozo)
    return b"".join(partes)


def _json_de(cuerpo: bytes) -> object:
    """Strict UTF-8, then JSON: anything else is a failed exchange."""
    try:
        texto = cuerpo.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TransporteFallido() from exc
    try:
        return json.loads(texto)
    except ValueError as exc:
        raise TransporteFallido() from exc
