"""The TypeSafe System One adapter: one fixed destination, one bounded exchange.

Capa: infrastructure (2). It is the only place that knows the provider's
address, reads its credential and opens a socket for a System One decision; the
domain module decides what a request and an answer may be, and the route turns
this module's failures into HTTP.

The exchange is bounded, and every bound is a decision:

- **one destination.** `URL` is written here, never built from the request: no
  member of the body can change where the call goes.
- **one credential.** `TYPESAFE_API_KEY` from the environment, and nothing
  else: a caller cannot pass a key, and a missing, blank or unsendable one
  (anything but printable ASCII) is refused before any client exists. The key
  only travels in the `Authorization` header: never in the URL, the body, a log
  or an error text.
- **the user's proxy is not the product's.** `trust_env=False`: an environment
  proxy does not see the request or the key.
- **no redirects.** `follow_redirects=False`: a redirect is an unlisted status
  and therefore a failed exchange, not a new destination.
- **one wall.** Thirty seconds cover DNS, connection, sending, headers and the
  whole body. A socket timeout is per operation and the resolver has none, so
  the exchange runs in a thread the caller stops waiting for at the deadline,
  and its socket is shut down and closed (the wall of `brain_health.sonda`,
  plus the close that wakes a blocked read on Windows). What no cut can wake, a
  name being resolved or a TLS handshake, ends on its own and sends nothing.
- **a bounded read.** The body is asked for unencoded, and a 200 that arrives
  encoded anyway is a failed exchange. It is read piece by piece, as the network
  hands it over, and refused past 2 MiB received before it is decoded or parsed:
  never an unbounded `read`, never a truncated body parsed as if it were whole.
- **nothing raw comes back.** Only the decoded JSON value of a 200 does; an
  error status is a typed failure with its status (and `Retry-After`), and the
  provider's error body is never read, so it can never be returned.
"""

import json
import os
import threading
import time
from collections.abc import Callable, Mapping

import httpx

from multiagentg.infrastructure.brain_health import sonda

#: The one destination of a System One decision.
URL = "https://api.typesafe.ai/v1/systemone"

#: The only credential source.
CLAVE_ENV = "TYPESAFE_API_KEY"

#: A response over this is refused, never truncated.
MAX_BYTES = 2 * 1024 * 1024

#: One wall for the whole exchange, in seconds.
PLAZO_S = 30.0

#: The smallest timeout handed to a socket: zero or less means "no timeout".
MINIMO_S = 0.001

#: The name of the thread an exchange runs in.
HILO = "systemone"

#: The `trace` events of httpcore that hand over a new socket: TCP, then TLS.
SOCKETS_NUEVOS = (
    "connection.connect_tcp.complete",
    "connection.start_tls.complete",
)

#: The upstream statuses the product preserves; every other non-200 is a 502.
ESTADOS_CONSERVADOS = (400, 401, 402, 403, 422, 429, 500)

#: The clock of the budget each operation and read is given. The tests replace it
#: to prove the budget is cumulative without waiting thirty seconds.
_RELOJ = time.monotonic


class SinClave(Exception):
    """No usable credential in the environment: nothing is opened."""


class TransporteFallido(Exception):
    """The exchange failed or its answer cannot be trusted: a 502 at the route."""


class ErrorUpstream(Exception):
    """An upstream status the product preserves, with its status and Retry-After."""

    def __init__(self, estado: int, retry_after: str | None = None) -> None:
        self.estado = estado
        self.retry_after = retry_after
        super().__init__(f"upstream answered HTTP {estado}")


class Plazo(sonda._Plazo):
    """The one wall of an exchange: `sonda`'s deadline, fed by httpx.

    The base keeps the live sockets and shuts them down; here the clock is
    injectable, the sockets come from the request's `trace` hook and the cut
    also closes them.
    """

    def __init__(self, segundos: float, reloj=None) -> None:
        super().__init__(segundos)
        self._reloj = _RELOJ if reloj is None else reloj
        self._limite = self._reloj() + segundos

    def restante(self) -> float:
        """What is left of the budget, in seconds (never more than it started with)."""
        return self._limite - self._reloj()

    def anotar(self, evento: str, datos: Mapping) -> None:
        """Keep each socket httpcore opens, before anything is sent over it.

        Past the wall it raises instead, so a name or a handshake that ends late
        sends nothing.
        """
        if evento not in SOCKETS_NUEVOS:
            return
        sock = datos["return_value"].get_extra_info("socket")
        try:
            self.registrar(sock)
        except TimeoutError:
            sock.close()
            raise

    def cortar(self) -> None:
        """Shut the sockets down and close them, to wake a blocked read.

        The shutdown does it on Linux; on Windows only closing the socket does.
        """
        super().cortar()
        with self._cerrojo:
            sockets = list(self._sockets)
        for sock in sockets:
            sock.close()


def _abrir_cliente_httpx(plazo: Plazo) -> httpx.Client:
    """The real client: no environment proxy, no redirects, the remaining budget.

    The timeout is per operation, which is all httpx offers; the exchange as a
    whole is bounded by the wall (`_dentro_de_la_pared`).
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
    network failure, the wall, an unlisted status, an oversized body, or one
    that is not strict UTF-8 JSON.
    """
    clave = _clave()
    contenido = json.dumps(peticion)
    plazo = Plazo(PLAZO_S)
    cuerpo = _dentro_de_la_pared(plazo, lambda: _intercambio(clave, contenido, plazo))
    return _json_de(cuerpo)


def _clave() -> str:
    """The credential, or `SinClave`: absent, blank or unfit for a header."""
    clave = os.environ.get(CLAVE_ENV, "").strip()
    if not clave or not clave.isascii() or not clave.isprintable():
        raise SinClave()
    return clave


def _dentro_de_la_pared(plazo: Plazo, trabajo: Callable[[], bytes]) -> bytes:
    """Run the exchange in a thread the wall can abandon.

    Past the wall the caller stops waiting and the socket is cut, which ends the
    abandoned thread. One still resolving, connecting or in the TLS handshake
    ends when that step does (each but the resolver has its socket timeout), and
    sends nothing.
    """
    salida: list[bytes | Exception] = []

    def correr() -> None:
        try:
            salida.append(trabajo())
        except Exception as exc:
            salida.append(exc)

    hilo = threading.Thread(target=correr, name=HILO, daemon=True)
    hilo.start()
    hilo.join(PLAZO_S)
    if hilo.is_alive():
        plazo.cortar()
        raise TransporteFallido()
    resultado = salida[0] if salida else TransporteFallido()
    if isinstance(resultado, Exception):
        raise resultado
    return resultado


def _intercambio(clave: str, contenido: str, plazo: Plazo) -> bytes:
    """One request and its answer: the body of a 200, or the typed failure."""
    try:
        with (
            _abrir_cliente_httpx(plazo) as cliente,
            cliente.stream(
                "POST",
                URL,
                headers={
                    "Authorization": f"Bearer {clave}",
                    "Content-Type": "application/json",
                    # The cap counts what arrives, so nothing may arrive packed.
                    "Accept-Encoding": "identity",
                },
                content=contenido,
                timeout=httpx.Timeout(max(plazo.restante(), MINIMO_S)),
                extensions={"trace": plazo.anotar},
            ) as respuesta,
        ):
            plazo.comprobar()
            if respuesta.status_code != 200:
                raise _fallo_de_estado(respuesta.status_code, respuesta.headers)
            codificacion = _cabecera(respuesta.headers, "content-encoding")
            if codificacion is not None and codificacion.lower() != "identity":
                raise TransporteFallido()
            return _leer_acotado(respuesta, plazo)
    except (httpx.HTTPError, OSError) as exc:
        raise TransporteFallido() from exc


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
    """Read the body piece by piece, inside the cap and inside the budget.

    The bytes are the ones received, never decoded: a decoder would expand a
    small compressed piece far past the cap before it could be counted. No piece
    size is asked for: with one, httpx holds what arrives until the piece is
    full, and a drip would never reach the check. Past `MAX_BYTES` it raises;
    the bytes already read are dropped, never parsed.
    """
    partes: list[bytes] = []
    total = 0
    for trozo in respuesta.iter_raw():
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
    except (ValueError, RecursionError) as exc:
        raise TransporteFallido() from exc
