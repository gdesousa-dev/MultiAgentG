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
- `RedactaClaveDeSesion`: tapa la clave en el log de uvicorn, que también anota
  las peticiones rechazadas.
"""

import logging
import re
import secrets
from collections.abc import Iterable
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Receive, Scope, Send

NOMBRE_DE_LA_CLAVE = "session_api_key"
CIERRE_SIN_AUTENTICAR = 4001
TAPADO = "<redactado>"

_CLAVE_EN_EL_TEXTO = re.compile(
    "(" + re.escape(NOMBRE_DE_LA_CLAVE) + r"=)[^&\s\"']*", re.IGNORECASE
)


def _como_bytes(texto: str) -> bytes:
    # compare_digest lanza TypeError con un str no ASCII, y un JSON puede traer
    # sustitutos sueltos: se compara siempre en bytes.
    return texto.encode("utf-8", "surrogatepass")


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
        buscada = _como_bytes(candidata)
        encontrada = False
        for clave in self:
            if secrets.compare_digest(buscada, _como_bytes(clave)):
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


def _tapar(texto: str) -> str:
    return _CLAVE_EN_EL_TEXTO.sub(r"\1" + TAPADO, texto)


class RedactaClaveDeSesion(logging.Filter):
    """Tapa `session_api_key=...` en las líneas de log antes de escribirlas.

    Tapa dentro del mensaje y de cada argumento, sin juntarlos: el formateador
    del access log de uvicorn desempaqueta `record.args` como una tupla de cinco.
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
