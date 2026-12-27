"""La guardia del servidor vendido: lo que `mag` exige además de lo que el vendor trae.

Capa: infrastructure (vive con el montaje del servidor vendido). No importa el
vendor, así que funciona y se prueba sin él.

El servidor vendido autentica con `clave in config.session_api_keys` en seis
sitios (las rutas /api, las /v1 que no son nuestras y los dos WebSockets de
eventos), deja entrar la clave por la URL de los WebSockets, y uvicorn escribe
esa URL en su log. En vez de parchear el vendor, `create_app` monta estas piezas:

- `ClavesDeSesion`: la lista que recibe el vendor en su config. Su `in` compara
  con `secrets.compare_digest` y no cortocircuita, y no se puede construir vacía
  (con la lista vacía el vendor deja pasar a todos).
- `SinClaveEnLaUrl`: rechaza el apretón de manos de un WebSocket que trae la
  clave en la URL. La UI y el cliente del SDK autentican con el primer mensaje;
  la cabecera `X-Session-API-Key` sigue valiendo para clientes que no son un
  navegador.
- `HostOriginGuard`: rechaza Host y Origin ajenos en HTTP y en el apretón de
  manos de los WebSockets, aunque la clave sea válida (P-059). La decisión de
  qué Host y qué Origin son admisibles vive en `infrastructure/api/security.py`;
  esta pieza solo la aplica.
- `RedactaClaveDeSesion`: tapa la clave en el log de uvicorn, que también anota
  las peticiones rechazadas, y tapa también el valor de una clave con permiso
  (B-35), que lleva su marca pública y por tanto se reconoce sin guardarla, y los
  valores literales de la superposición `request` de un agente declarado, que
  viajan con las llamadas de ESE agente (`registrar_tapados`).
"""

import logging
import re
import secrets
from collections.abc import Iterable
from urllib.parse import parse_qs

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from multiagentg.domain.clave_api import PREFIJO
from multiagentg.infrastructure.api.security import check_host_and_origin, como_bytes

NOMBRE_DE_LA_CLAVE = "session_api_key"
CIERRE_SIN_AUTENTICAR = 4001
CIERRE_CLIENTE_AJENO = 4003
TAPADO = "<redactado>"

#: How many literal values of a per-agent `request` overlay are remembered for
#: redaction, and the shortest one that is remembered. A short value ("gzip",
#: "acme", a temperature) appears in innocent lines too often, and masking it
#: would blank the log out instead of protecting it; a credential does not.
TAPADOS_MAXIMO = 64
TAPADO_MINIMO = 8

_CLAVE_EN_EL_TEXTO = re.compile(
    "(" + re.escape(NOMBRE_DE_LA_CLAVE) + r"=)[^&\s\"']*", re.IGNORECASE
)

#: El valor de una clave con permiso, por su marca (B-35). La marca es pública
#: a propósito (`domain.clave_api.PREFIJO`): es lo que permite tapar el valor en
#: un log sin que nadie guarde el valor para reconocerlo. Un carácter de más o
#: de menos no delata nada: el valor real son 43 de `token_urlsafe`.
_CLAVE_DE_PERMISO_EN_EL_TEXTO = re.compile(re.escape(PREFIJO) + r"[A-Za-z0-9_\-]+")

#: The literal text values an agent's `request` overlay carries, in the order
#: they were registered. A credential rides on a header or a body field of ONE
#: agent's calls, and nothing in the log may repeat it: a pydantic error of the
#: seeded LLM, a traceback or any line that dumps the request would otherwise
#: write it out, which is the one thing the overlay must never do.
_TAPADOS: list[str] = []


def registrar_tapados(valores: Iterable[str]) -> None:
    """Remember overlay values so no log line repeats them.

    Bounded and oldest-first: the list is what a filter walks on every record,
    so it cannot grow with every agent that ever ran. Values shorter than
    `TAPADO_MINIMO` are not remembered, and a value already remembered is not
    repeated.
    """
    for valor in valores:
        if not isinstance(valor, str) or len(valor) < TAPADO_MINIMO:
            continue
        if valor in _TAPADOS:
            continue
        _TAPADOS.append(valor)
        while len(_TAPADOS) > TAPADOS_MAXIMO:
            _TAPADOS.pop(0)


class ClavesDeSesion(list[str]):
    """Las claves de sesión del vendor, con `in` en tiempo constante.

    Es una lista normal para el vendor (truthiness, índices, iteración); solo el
    operador `in`, que es el que usa para autenticar, cambia: recorre todas las
    claves y compara con `secrets.compare_digest`.
    """

    def __init__(self, claves: Iterable[str] = ()) -> None:
        lista = list(claves)
        if not lista or not all(isinstance(c, str) and c for c in lista):
            raise ValueError(
                "hace falta al menos una clave de sesión y ninguna puede ir vacía: "
                "con la lista vacía el servidor vendido deja pasar a todos"
            )
        super().__init__(lista)

    def __contains__(self, candidata: object, /) -> bool:
        if not isinstance(candidata, str):
            return False
        buscada = como_bytes(candidata)
        encontrada = False
        for clave in self:
            if secrets.compare_digest(buscada, como_bytes(clave)):
                encontrada = True
        return encontrada


def _lleva_la_clave_en_la_url(scope: Scope) -> bool:
    consulta = scope.get("query_string", b"").decode("latin-1")
    return NOMBRE_DE_LA_CLAVE in parse_qs(consulta, keep_blank_values=True)


class SinClaveEnLaUrl:
    """Middleware ASGI: un WebSocket con la clave en la URL no se acepta.

    Cierra antes de aceptar (el cliente ve un 403) y el vendor no llega a ver la
    petición. Solo mira WebSockets: el HTTP no autentica por la URL.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket" and _lleva_la_clave_en_la_url(scope):
            await send(
                {
                    "type": "websocket.close",
                    "code": CIERRE_SIN_AUTENTICAR,
                    "reason": "session_api_key no va en la URL: usa el primer mensaje",
                }
            )
            return
        await self.app(scope, receive, send)


class HostOriginGuard:
    """Middleware ASGI: Host y Origin ajenos no entran, ni con clave válida.

    El servidor vendido autentica con la clave de sesión en sus `/api/*` y
    `/sockets/*`, pero no mira ni el Host ni el Origin: una página de rebinding
    (o cualquier sitio con la clave) colaba su petición (P-059). Esta pieza lo
    cierra para HTTP y para el apretón de manos de los WebSockets, con la
    decisión única de `api/security.py`: no decide aquí qué es un cliente
    nuestro.

    Un WebSocket con Host u Origin ajeno se rechaza antes de aceptar, igual que
    `SinClaveEnLaUrl` rechaza la clave en la URL: el apretón no llega al vendor.
    """

    def __init__(self, app: ASGIApp, puerto: int | None = None) -> None:
        self.app = app
        self.puerto = puerto

    def _puerto_esperado(self, scope: Scope) -> int | None:
        """El puerto que sirve esta app, para exigirlo en el Host.

        `mag server` lo pasa al montarla; sin él (app de pruebas), el puerto real
        de la conexión basta: un cliente legítimo declara el que marcó.
        """
        if self.puerto:
            return self.puerto
        servidor = scope.get("server")
        if isinstance(servidor, (list, tuple)) and len(servidor) == 2:
            puerto = servidor[1]
            return puerto if isinstance(puerto, int) else None
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            cabeceras = Headers(scope=scope)
            motivo = check_host_and_origin(
                cabeceras.get("host"),
                cabeceras.get("origin"),
                self._puerto_esperado(scope),
            )
            if motivo is not None:
                if scope["type"] == "websocket":
                    await send(
                        {
                            "type": "websocket.close",
                            "code": CIERRE_CLIENTE_AJENO,
                            "reason": motivo,
                        }
                    )
                    return
                from fastapi.responses import JSONResponse

                respuesta = JSONResponse({"detail": motivo}, status_code=403)
                await respuesta(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _tapar(texto: str) -> str:
    return tapar_conocidos(_CLAVE_EN_EL_TEXTO.sub(r"\1" + TAPADO, texto))


def tapar_conocidos(texto: str) -> str:
    """Hide what is a credential for certain: a permission key, a registered value."""
    tapado = _CLAVE_DE_PERMISO_EN_EL_TEXTO.sub(TAPADO, texto)
    # And the literal values a declared agent's `request` overlay carries: a
    # credential rides on ONE agent's headers or body fields, and a log line
    # that repeats the seeded LLM —a pydantic error, a traceback— would
    # otherwise write it out. They are replaced as they are, with no pattern
    # to guess: the value was registered where the overlay was applied
    # (`request_overlay.remember` → `registrar_tapados`).
    for valor in _TAPADOS:
        if valor in tapado:
            tapado = tapado.replace(valor, TAPADO)
    return tapado


class RedactaClaveDeSesion(logging.Filter):
    """Tapa la clave en las líneas de log antes de escribirlas.

    Tapa `session_api_key=...`, que es la que el servidor vendido admite por la
    URL de un WebSocket y uvicorn anota, y el valor de una clave con permiso
    (B-35), que lleva su marca pública y se reconoce por ella. Tapa también los
    valores literales de la superposición `request` de un agente declarado
    (`registrar_tapados`), que es lo que una credencial de un solo agente lleva
    en su cabecera o en su campo de cuerpo. Tapa dentro del mensaje y de cada
    argumento, sin juntarlos: el formateador del access log de uvicorn
    desempaqueta `record.args` como una tupla de cinco.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _tapar(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                _tapar(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        return True


def instalar_filtro_de_logs() -> None:
    """Pone la redacción en los dos loggers de uvicorn (idempotente).

    uvicorn anota la URL completa de cada WebSocket, también la de los que se
    rechazan, y el access log hace lo mismo con el HTTP.
    """
    for nombre in ("uvicorn.error", "uvicorn.access"):
        registro = logging.getLogger(nombre)
        if not any(isinstance(f, RedactaClaveDeSesion) for f in registro.filters):
            registro.addFilter(RedactaClaveDeSesion())
