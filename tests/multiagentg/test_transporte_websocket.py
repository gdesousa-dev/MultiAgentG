"""B-40: variante, transporte por modelo y su respeto del failover.

Qué es real y qué es falso, dicho una vez:

- **real**: los websockets de `test_transporte_websocket.py` de abajo. El
  servidor que contesta es uno de mentira marcado como falso
  (`websockets.sync.server.serve`, que hace el apretones de verdad), pero el
  camino que se prueba --cliente, esquemas, tramas, `Completion`, `Usage`,
  fallos-- es el de producción.
- **falso**: `complete_fn` (una función que devuelve lo que se le dice) y las
  conexiones de `ConexionFalsa`, que sustituyen al cliente sin abrir socket.

El failover se pinnea con el mismo guion corrido dos veces: con un
``brains.toml`` de siempre y con uno que declara las tres cosas de B-40. Lo
que decida la escalera tiene que salir igual en las dos.
"""

import contextlib
import json
import threading
import time

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Headers
from websockets.sync.server import Response, serve

from multiagentg.application.brain_routing.transport import TransportFailure
from multiagentg.domain.brain import BrainModel, BrainProfile, ModelVariant
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)
from multiagentg.infrastructure.brain_profiles.transporte_websocket import (
    TransporteWebsocket,
)

_RESPUESTA = {
    "choices": [{"message": {"content": "hola"}}],
    "usage": {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9},
}


def _perfil(modelo, **declaraciones):
    """Un perfil de un solo modelo, con lo que B-40 declara en él."""
    return BrainProfile(
        "g",
        "openai_compatible",
        "https://x.example/v1",
        modelo,
        "A",
        "",
        variants=declaraciones.get("variants", ()),
        transport=declaraciones.get("transport", "http"),
        cache_ttl_s=declaraciones.get("cache_ttl_s"),
    )


# --- la variante, sobre el camino HTTP de siempre (complete_fn falso) --------


def test_variante_resuelta_antes_de_la_llamada():
    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return _RESPUESTA

    perfil = _perfil(
        "gpt-5#high", variants=(ModelVariant(name="high", suffix="-high"),)
    )
    LiteLLMTransport(complete_fn=falso).complete(perfil, [], None)
    assert visto["model"] == "openai/gpt-5-high"


def test_variante_del_modelo_en_el_bloque_models():
    """Con bloque `models` la variante es del modelo, como el precio."""
    from dataclasses import replace

    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return _RESPUESTA

    perfil = BrainProfile(
        "g",
        "openai_compatible",
        "https://x.example/v1",
        "gpt-5",
        "A",
        "",
        (
            BrainModel(
                "gpt-5",
                True,
                "active",
                "manual",
                variants=(ModelVariant(name="high", suffix="-high"),),
            ),
        ),
    )
    LiteLLMTransport(complete_fn=falso).complete(
        replace(perfil, model="gpt-5#high"), [], None
    )
    assert visto["model"] == "openai/gpt-5-high"


def test_variante_no_declarada_es_peticion_invalida():
    transporte = LiteLLMTransport(complete_fn=lambda **kwargs: _RESPUESTA)
    with pytest.raises(TransportFailure) as caught:
        transporte.complete(_perfil("gpt-5#high"), [], None)
    assert caught.value.kind is FailureKind.INVALID_REQUEST


def test_sin_variante_el_modelo_va_tal_cual():
    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return _RESPUESTA

    LiteLLMTransport(complete_fn=falso).complete(_perfil("gpt-5"), [], None)
    assert visto["model"] == "openai/gpt-5"


def test_marca_sola_no_es_una_variante():
    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return _RESPUESTA

    LiteLLMTransport(complete_fn=falso).complete(_perfil("gpt-5#"), [], None)
    assert visto["model"] == "openai/gpt-5"


# --- el transporte websocket, con conexión falsa ------------------------------


class ConexionFalsa:
    """Un websocket de mentira: guarda lo que se le manda y contesta lo que se
    le dice. No abre ningún socket."""

    def __init__(self, respuesta="", excepcion=None):
        self.respuesta = respuesta
        self.excepcion = excepcion
        self.enviado = []
        self.cerrada = False

    def __enter__(self):
        return self

    def __exit__(self, *tipo):
        self.cerrada = True

    def send(self, mensaje):
        self.enviado.append(mensaje)

    def recv(self, timeout=None):
        if self.excepcion is not None:
            raise self.excepcion
        return self.respuesta


def _websocket(perfil, conexion):
    return TransporteWebsocket(
        conectar=lambda uri, *, cabeceras, timeout_s: conexion
    ).complete(perfil, [{"role": "user", "content": "hi"}], None)


def test_el_websocket_manda_una_trama_y_devuelve_el_chat():
    conexion = ConexionFalsa(json.dumps(_RESPUESTA))
    respuesta = _websocket(_perfil("gpt-5", transport="websocket"), conexion)
    peticion = json.loads(conexion.enviado[0])
    assert peticion == {
        "model": "gpt-5",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 4096,
    }
    assert "".join(c.text for c in respuesta.chunks) == "hola"
    assert respuesta.usage.prompt_tokens == 7
    assert conexion.cerrada


def test_la_variante_viaja_resuelta_al_websocket():
    """El camino entero: el que despacha resuelve la variante antes de abrir el
    websocket, igual que en el camino HTTP."""
    conexion = ConexionFalsa(json.dumps(_RESPUESTA))
    transporte = LiteLLMTransport(
        transporte_websocket=TransporteWebsocket(
            conectar=lambda uri, *, cabeceras, timeout_s: conexion
        )
    )
    transporte.complete(
        _perfil(
            "gpt-5#high",
            variants=(ModelVariant("high", "-high"),),
            transport="websocket",
        ),
        [{"role": "user", "content": "hi"}],
        None,
    )
    assert json.loads(conexion.enviado[0])["model"] == "gpt-5-high"


def test_sin_clave_no_se_manda_authorization():
    visto = {}

    def abrir(uri, *, cabeceras, timeout_s):
        visto["cabeceras"] = cabeceras
        return ConexionFalsa(json.dumps(_RESPUESTA))

    TransporteWebsocket(conectar=abrir).complete(
        _perfil("gpt-5", transport="websocket"), [], None
    )
    assert visto["cabeceras"] is None


def test_la_clave_va_en_la_cabecera_y_no_en_la_url():
    visto = {}

    def abrir(uri, *, cabeceras, timeout_s):
        visto["uri"] = uri
        visto["cabeceras"] = cabeceras
        return ConexionFalsa(json.dumps(_RESPUESTA))

    TransporteWebsocket(conectar=abrir).complete(
        _perfil("gpt-5", transport="websocket"), [], "secreto"
    )
    assert visto["uri"] == "wss://x.example/v1"
    assert visto["cabeceras"] == [("Authorization", "Bearer secreto")]


def test_sin_base_url_no_hay_endpoint():
    perfil = _perfil("gpt-5", transport="websocket")
    perfil = BrainProfile(
        perfil.name,
        perfil.kind,
        "",
        perfil.model,
        perfil.band,
        "",
        transport="websocket",
    )
    with pytest.raises(TransportFailure) as caught:
        _websocket(perfil, ConexionFalsa(json.dumps(_RESPUESTA)))
    assert caught.value.kind is FailureKind.INVALID_REQUEST


def test_trama_que_no_es_el_chat_es_upstream():
    with pytest.raises(TransportFailure) as caught:
        _websocket(_perfil("gpt-5", transport="websocket"), ConexionFalsa("<html>"))
    assert caught.value.kind is FailureKind.UPSTREAM


def test_conexion_cerrada_sin_respuesta_es_upstream():
    with pytest.raises(TransportFailure) as caught:
        _websocket(
            _perfil("gpt-5", transport="websocket"),
            ConexionFalsa(excepcion=ConnectionClosed(None, None)),
        )
    assert caught.value.kind is FailureKind.UPSTREAM


# --- websockets de verdad contra un servidor falso marcado como falso --------


@contextlib.contextmanager
def _servidor_falso(manejador, *, process_request=None):
    """Un servidor websocket de mentilla: hace el apretones de verdad.

    Se marca como falso donde se usa: contesta con un JSON fijo que este
    fichero escribe, y no hay ningún modelo detrás.
    """
    servidor = serve(manejador, "127.0.0.1", 0, process_request=process_request)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        puerto = servidor.socket.getsockname()[1]
        yield f"http://127.0.0.1:{puerto}/v1"
    finally:
        servidor.shutdown()
        hilo.join(timeout=10)


def test_un_modelo_websocket_habla_por_websocket_de_verdad():
    visto = {}

    def manejador(ws):
        visto["peticion"] = json.loads(ws.recv())
        ws.send(json.dumps(_RESPUESTA))

    with _servidor_falso(manejador) as base_url:
        perfil = BrainProfile(
            "g",
            "openai_compatible",
            base_url,
            "gpt-5",
            "A",
            "",
            transport="websocket",
        )
        respuesta = LiteLLMTransport().complete(
            perfil, [{"role": "user", "content": "hi"}], None
        )
    assert visto["peticion"]["model"] == "gpt-5"
    assert "".join(c.text for c in respuesta.chunks) == "hola"
    assert respuesta.usage.completion_tokens == 2


def test_el_perfil_http_no_abre_websocket():
    """Sin `transport = "websocket"` la llamada es la de siempre, por litellm.

    El transporte websocket inyectado es un tripsis: si el perfil sin
    declaración lo usara, el test se oye."""

    class NoDeberiaUsarse:
        def complete(self, *args, **kwargs):
            raise AssertionError("sin transporte declarado no se abre websocket")

    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return _RESPUESTA

    transporte = LiteLLMTransport(
        complete_fn=falso, transporte_websocket=NoDeberiaUsarse()
    )
    respuesta = transporte.complete(_perfil("gpt-5"), [], None)
    assert visto["model"] == "openai/gpt-5"
    assert "".join(c.text for c in respuesta.chunks) == "hola"


def test_apreton_rechazado_con_401_es_authentication():
    def manejador_no_esperado(ws):
        raise AssertionError("apretón rechazado: el manejador no debería correr")

    def rechazar(conn, request):
        return Response(401, "Unauthorized", Headers())

    with _servidor_falso(manejador_no_esperado, process_request=rechazar) as base_url:
        perfil = BrainProfile(
            "g", "openai_compatible", base_url, "m", "A", "", transport="websocket"
        )
        with pytest.raises(TransportFailure) as caught:
            LiteLLMTransport().complete(perfil, [], "clave-mala")
    assert caught.value.kind is FailureKind.AUTHENTICATION


def test_la_clave_llega_en_la_cabecera_del_apreton():
    vistas = {}

    def manejador(ws):
        vistas["peticion"] = json.loads(ws.recv())
        ws.send(json.dumps(_RESPUESTA))

    def process_request(conn, request):
        vistas["autorizacion"] = request.headers.get("authorization")
        return None

    with _servidor_falso(manejador, process_request=process_request) as base_url:
        perfil = BrainProfile(
            "g", "openai_compatible", base_url, "m", "A", "", transport="websocket"
        )
        LiteLLMTransport().complete(perfil, [], "secreto")
    assert vistas["autorizacion"] == "Bearer secreto"


def test_servidor_que_cierra_sin_contestar_es_upstream():
    def manejador(ws):
        ws.close()

    with _servidor_falso(manejador) as base_url:
        perfil = BrainProfile(
            "g", "openai_compatible", base_url, "m", "A", "", transport="websocket"
        )
        with pytest.raises(TransportFailure) as caught:
            LiteLLMTransport().complete(perfil, [], None)
    assert caught.value.kind is FailureKind.UPSTREAM


def test_servidor_que_no_contesta_agota_el_timeout_del_perfil():
    # El falso contesta tarde a propósito (2 s), y el perfil declara 1 s: lo
    # que se mide es que el transporte vuelve con TIMEOUT y no se cuelga.
    def manejador(ws):
        time.sleep(2.0)

    with _servidor_falso(manejador) as base_url:
        perfil = BrainProfile(
            "g",
            "openai_compatible",
            base_url,
            "m",
            "A",
            "",
            transport="websocket",
            timeout_s=1.0,
        )
        with pytest.raises(TransportFailure) as caught:
            LiteLLMTransport().complete(perfil, [], None)
    assert caught.value.kind is FailureKind.TIMEOUT


def test_websocket_local_manda_none_y_conserva_las_herramientas():
    conexion = ConexionFalsa(json.dumps(_RESPUESTA))
    mensajes = [{"role": "user", "content": "hi"}]
    herramientas = [
        {
            "type": "function",
            "function": {"name": "clock", "parameters": {"type": "object"}},
        }
    ]
    perfil = BrainProfile(
        "l",
        "local",
        "http://127.0.0.1:11434/v1",
        "m",
        "A",
        "",
        transport="websocket",
        max_tokens=256,
    )
    TransporteWebsocket(
        conectar=lambda uri, *, cabeceras, timeout_s: conexion
    ).complete(perfil, mensajes, None, tools=herramientas)
    assert json.loads(conexion.enviado[0]) == {
        "model": "m",
        "messages": mensajes,
        "max_tokens": 256,
        "tools": herramientas,
        "reasoning_effort": "none",
    }


def test_websocket_no_local_manda_el_reasoning_explicito():
    conexion = ConexionFalsa(json.dumps(_RESPUESTA))
    perfil = BrainProfile(
        "r",
        "openai_compatible",
        "https://x.example/v1",
        "m",
        "B",
        "K",
        transport="websocket",
        reasoning_effort="future-provider-value",
    )
    _websocket(perfil, conexion)
    peticion = json.loads(conexion.enviado[0])
    assert peticion["reasoning_effort"] == "future-provider-value"
    assert peticion["model"] == "m"


def test_websocket_una_variante_usa_el_reasoning_de_su_modelo():
    conexion = ConexionFalsa(json.dumps(_RESPUESTA))
    perfil = BrainProfile(
        "g",
        "openai_compatible",
        "https://x.example/v1",
        "gpt-5#high",
        "A",
        "",
        models=(
            BrainModel(
                "gpt-5",
                True,
                "active",
                "manual",
                variants=(ModelVariant("high", "-high"),),
                transport="websocket",
                reasoning_effort="model-choice",
            ),
        ),
        transport="websocket",
        reasoning_effort="profile-ignored",
    )
    LiteLLMTransport(
        transporte_websocket=TransporteWebsocket(
            conectar=lambda uri, *, cabeceras, timeout_s: conexion
        )
    ).complete(perfil, [{"role": "user", "content": "hi"}], None)
    peticion = json.loads(conexion.enviado[0])
    assert peticion["model"] == "gpt-5-high"
    assert peticion["reasoning_effort"] == "model-choice"
    assert peticion["messages"] == [{"role": "user", "content": "hi"}]
    assert peticion["max_tokens"] == 4096
