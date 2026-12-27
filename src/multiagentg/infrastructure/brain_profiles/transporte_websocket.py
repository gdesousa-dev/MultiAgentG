"""El transporte websocket del chat OpenAI-compatible (infrastructure, B-40).

Un modelo declara `transport = "websocket"` en ``brains.toml`` y su llamada
viaja por un websocket en vez de por el HTTP de siempre. Este módulo es esa
mitad; la elección por modelo vive en `litellm_transport`, que es el
transporte que el producto cablea en todas partes (el router, el calentamiento
y el bench pasan por él), así que declarar el transporte no obliga a cambiar
ningún cable: quien no declara nada sigue en HTTP.

**Una llamada es una conexión.** Se abre el apretones, se manda UNA trama de
petición, se lee UNA trama de respuesta y se cierra. No hay conexión
permanente que reutilizar: el servidor puede ser local y de un solo hilo, y un
websocket vivo entre peticiones sería estado compartido que nadie pidió. Lo
que se gana respecto al HTTP es el canal que el proveedor ya expone (el mismo
que usa su API de tiempo real), no una sesión de negocio.

**El endpoint es el `base_url` del perfil con el esquema cambiado**
(`http`->`ws`, `https`->`wss`): un perfil que apunta a
`https://api.ejemplo/v1` habla por `wss://api.ejemplo/v1`. Un `base_url` que
ya viene como `ws://`/`wss://` se usa tal cual. La clave va en la cabecera
`Authorization` del apretones y **nunca en la URL** (P-059): una clave en la
query acaba en los registros de cualquiera que esté en medio.

The resolved `reasoning_effort` is also included when the selected profile
declares or defaults one (P-103).

**Las tramas hablan los nombres de la API de chat que el camino HTTP ya
habla** (`model`, `messages`, `max_tokens`, `tools`), y la respuesta es el
mismo JSON que el camino HTTP lee: `choices` con su `message` (texto y
`tool_calls`) y el `usage` que el proveedor contó. `Completion` y su `Usage`
significan aquí exactamente lo que significan allí, porque se leen con las
mismas funciones: un campo que el servidor no manda no se inventa, y un uso
todo ceros es «no contestó nada», no «contestó cero» (P-115).

Los fallos se mapean al mismo vocabulario de `FailureKind` que el camino
HTTP, para que la escalera decida igual: un apretones rechazado con 401 es
AUTHENTICATION y con 403 PERMISSION (el router no salta ante ninguna de las
dos, P-080), un tiempo agotado es TIMEOUT, y una conexión que no llega o una
respuesta que no es el JSON del chat es UPSTREAM --que es lo que el ledger
enfría tras tres fallos seguidos--.
"""

import json
from urllib.parse import urlsplit, urlunsplit

import websockets

from multiagentg.application.brain_routing.transport import (
    Completion,
    LLMTransport,
    TextChunk,
    TransportFailure,
)
from multiagentg.domain.brain import partir_variante, reasoning_effort_of
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    _choices_of,
    _finish_of,
    _text_of,
    _tool_calls_of,
    _uso_de,
)

#: Tope de una trama de respuesta. No es una política de producto: es la
#: guarda de memoria de un JSON que entra entero en el proceso, como el
#: cuerpo de cualquier respuesta HTTP. 16 MiB de texto son órdenes de
#: magnitud más que una respuesta de chat.
TAMAÑO_MAXIMO = 16 * 1024 * 1024

#: Estados del apretones que significan lo mismo que su fallo HTTP.
_APRETON = ((401, FailureKind.AUTHENTICATION), (403, FailureKind.PERMISSION))


class TransporteWebsocket(LLMTransport):
    """El chat por websocket: una conexión por llamada, como se ha dicho.

    La apertura de la conexión se inyecta (`conectar`), que en producción es
    `websockets.sync.client.connect`: la prueba la sustituye por un servidor
    falso marcado como falso, y el transporte no se entera.
    """

    def __init__(self, conectar=None):
        self._conectar = conectar or _abrir

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        cuerpo = {
            "model": profile.model,
            "messages": messages,
            "max_tokens": profile.max_tokens,
        }
        base, _ = partir_variante(profile.model)
        reasoning_effort = reasoning_effort_of(profile, base)
        if reasoning_effort is not None:
            cuerpo["reasoning_effort"] = reasoning_effort
        if tools:
            # Sin herramientas no se manda el campo, igual que en el camino
            # HTTP: un `tools: []` es un error en varias APIs.
            cuerpo["tools"] = tools
        if options is not None:
            _aplicar_opciones(cuerpo, profile, options)
        try:
            with self._conectar(
                _uri_de_websocket(profile.base_url),
                cabeceras=_cabeceras(
                    api_key,
                    options.session_id if options is not None else None,
                    options.overlay_for(profile.name) if options is not None else None,
                ),
                timeout_s=profile.timeout_s,
            ) as conexion:
                conexion.send(json.dumps(cuerpo, ensure_ascii=False))
                cruda = conexion.recv(timeout=profile.timeout_s)
        except TransportFailure:
            raise
        except websockets.InvalidStatus as e:
            raise _fallo_de_apreton(e) from e
        except websockets.InvalidURI as e:
            raise TransportFailure(
                FailureKind.INVALID_REQUEST, f"uri de websocket inválida: {e}"
            ) from e
        except TimeoutError as e:
            raise TransportFailure(
                FailureKind.TIMEOUT, "el websocket no contestó a tiempo"
            ) from e
        except websockets.WebSocketException as e:
            raise TransportFailure(FailureKind.UPSTREAM, str(e)) from e
        except OSError as e:
            raise TransportFailure(
                FailureKind.UPSTREAM, f"no hay conexión con el cerebro: {e}"
            ) from e
        respuesta = _deserializar(cruda)
        return Completion(
            tuple(
                TextChunk(_text_of(choice), _tool_calls_of(choice), _finish_of(choice))
                for choice in _choices_of(respuesta)
            ),
            _uso_de(respuesta),
        )


def _aplicar_opciones(cuerpo: dict, perfil, options) -> None:
    """Las opciones de la petición en la trama, con su tope acotado (spec 039).

    Los nombres son los de la API de chat que la trama ya habla, y el tope de
    salida pedido solo puede bajar el del perfil. La afinidad de sesión NO va
    aquí: viaja en la cabecera del apretón de manos (`x-litellm-session-id`),
    que es el metadato de la petición en este transporte.
    """
    if options.max_tokens is not None:
        cuerpo["max_tokens"] = min(options.max_tokens, perfil.max_tokens)
    for campo in (
        "temperature",
        "top_p",
        "reasoning_effort",
        "tool_choice",
        "parallel_tool_calls",
    ):
        valor = getattr(options, campo)
        if valor is not None:
            cuerpo[campo] = valor
    overlay = options.overlay_for(perfil.name)
    if overlay is not None:
        for campo, valor in overlay.body:
            cuerpo.setdefault(campo, valor)


def _abrir(uri, *, cabeceras, timeout_s):
    """La conexión de verdad: el cliente síncrono de `websockets`."""
    from websockets.sync.client import connect

    return connect(
        uri,
        additional_headers=cabeceras,
        open_timeout=timeout_s,
        close_timeout=timeout_s,
        max_size=TAMAÑO_MAXIMO,
    )


def _cabeceras(api_key, session_id=None, overlay=None):
    """Las cabeceras del apretón: la clave y la afinidad de sesión, si hay.

    Sin clave no se manda `Authorization` inventada: el centinela del camino
    HTTP (`ollama`) es una convención de litellm para sus clientes, no algo
    que se le pueda mandar a un servidor en una cabecera. La sesión (spec 039)
    viaja como `x-litellm-session-id`, la misma cabecera que manda el camino
    HTTP, y solo cuando la petición la trae. Las de la superposición del agente
    que llama van también aquí, sin tocar la clave.
    """
    cabeceras = []
    if overlay is not None:
        cabeceras += [
            (nombre, valor)
            for nombre, valor in overlay.headers
            if nombre.lower() != "authorization"
        ]
    if api_key:
        cabeceras.append(("Authorization", f"Bearer {api_key}"))
    if session_id is not None:
        cabeceras.append(("x-litellm-session-id", session_id))
    return cabeceras or None


def _uri_de_websocket(base_url):
    """El `base_url` del perfil con el esquema cambiado a ws/wss."""
    if not base_url:
        raise TransportFailure(
            FailureKind.INVALID_REQUEST,
            "el perfil no declara base_url y un websocket no tiene endpoint "
            "por defecto",
        )
    partes = urlsplit(base_url)
    if partes.scheme in ("ws", "wss"):
        return base_url
    if partes.scheme == "http":
        esquema = "ws"
    elif partes.scheme == "https":
        esquema = "wss"
    else:
        raise TransportFailure(
            FailureKind.INVALID_REQUEST,
            f"el base_url {base_url!r} no es http, https, ws ni wss",
        )
    return urlunsplit((esquema, partes.netloc, partes.path or "/", partes.query, ""))


def _fallo_de_apreton(exc: websockets.InvalidStatus) -> TransportFailure:
    """El fallo de un apretones rechazado, con su estado HTTP."""
    estado = getattr(getattr(exc, "response", None), "status_code", None)
    for codigo, kind in _APRETON:
        if estado == codigo:
            return TransportFailure(kind, f"apretón rechazado con {estado}")
    return TransportFailure(FailureKind.UPSTREAM, f"apretón rechazado con {estado}")


def _deserializar(cruda) -> dict:
    """La respuesta del servidor, de texto JSON a objeto.

    Una trama que no es el JSON del chat es un fallo del servidor, no una
    respuesta vacía: se dice UPSTREAM con lo que llegó, en vez de devolver
    una respuesta inventada.
    """
    if isinstance(cruda, bytes):
        cruda = cruda.decode("utf-8", "replace")
    try:
        respuesta = json.loads(cruda)
    except ValueError as e:
        raise TransportFailure(
            FailureKind.UPSTREAM, f"la respuesta no es JSON del chat: {e}"
        ) from e
    if not isinstance(respuesta, dict):
        raise TransportFailure(
            FailureKind.UPSTREAM, "la respuesta no es un objeto JSON"
        )
    return respuesta
