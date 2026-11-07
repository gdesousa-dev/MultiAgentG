"""Los mensajes de las conversaciones del servidor vendido pasan por los hooks (P-043).

El servidor vendido recibe los mensajes de un usuario por un único sitio:
`EventService.send_message`. Lo llaman la ruta REST de eventos, el socket de la
interfaz, el de sesión, la ruta OpenAI-compatible `/v1` y el arranque de una
conversación, y también las ACP: da igual la integración, todas acaban ahí. Por
eso el enganche cuelga de ese método y la política es la misma para todas.

Aquí, con módulos de mentira que tienen solo lo que envuelve la puerta (como
`test_gate_superficies.py`): `pre_message` antes de que el mensaje salga hacia el
agente y `post_message` cuando la respuesta ya se recibió.
"""

import asyncio
import json
import types

import pytest

from multiagentg.infrastructure.agent_server import gate_mensajes
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    Confirmaciones,
    EjecucionNoAutorizada,
)

#: Lo que manda la ruta OpenAI-compatible del vendor: bloques de contenido.
MENSAJE_V1 = types.SimpleNamespace(role="user", content=[{"type": "text", "text": "x"}])
#: Lo que manda una conversación ACP: texto suelto.
MENSAJE_ACP = types.SimpleNamespace(role="user", content="x")


class _Conversacion:
    def __init__(self):
        self.enviados = []

    def send_message(self, message):
        self.enviados.append(message)


class EventService:
    def __init__(self, conversacion):
        self._conversation = conversacion
        self.stored = types.SimpleNamespace(id="conv-1")
        self.corridas = 0

    async def send_message(self, message, run=False, _from_goal_loop=False):
        self._conversation.send_message(message)
        if run:
            self.corridas += 1


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    # Un registro de confirmaciones propio por test: una aprobación es de un
    # solo uso y un registro compartido las dejaría puestas de un test en otro.
    monkeypatch.setattr(gate_mensajes, "CONFIRMACIONES", Confirmaciones())
    return tmp_path


def _servicio(hooks=None):
    """Un `EventService` de mentira envuelto por la puerta de mensajes."""
    if hooks is not None:
        from pathlib import Path

        from multiagentg.infrastructure import doctor

        (Path(doctor.default_state_dir()) / "hooks.toml").write_text(
            hooks, encoding="utf-8"
        )
    conversacion = _Conversacion()
    modulo = types.SimpleNamespace(EventService=EventService)
    gate_mensajes._envolver_mensajes(modulo)
    return modulo.EventService(conversacion), conversacion


def test_con_pre_message_en_deny_el_mensaje_no_sale_de_la_conversacion(estado):
    servicio, conversacion = _servicio('pre_message = "deny"\n')
    with pytest.raises(EjecucionNoAutorizada) as error:
        asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert error.value.status_code == 403
    assert error.value.detalle["hook"] == "pre_message"
    assert conversacion.enviados == []
    assert servicio.corridas == 0


def test_con_pre_message_en_ask_hace_falta_la_decision(estado):
    servicio, conversacion = _servicio('pre_message = "ask"\n')
    with pytest.raises(EjecucionNoAutorizada) as error:
        asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert error.value.status_code == 409
    detalle = error.value.detalle
    assert detalle["confirmacion"]
    assert detalle["hook"] == "pre_message"
    assert conversacion.enviados == []
    assert servicio.corridas == 0


def test_aprobada_la_misma_operacion_el_mensaje_sale_una_vez(estado):
    servicio, conversacion = _servicio('pre_message = "ask"\n')
    with pytest.raises(EjecucionNoAutorizada) as pedido:
        asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert gate_mensajes.CONFIRMACIONES.aprobar(pedido.value.detalle["confirmacion"])
    asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert len(conversacion.enviados) == 1
    assert servicio.corridas == 1
    with pytest.raises(EjecucionNoAutorizada):
        asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert len(conversacion.enviados) == 1


def test_con_post_message_en_ask_no_se_pregunta_y_la_entrega_se_detiene(estado):
    """El mensaje ya salió y la respuesta ya llegó: no se pregunta, se detiene."""
    servicio, conversacion = _servicio('post_message = "ask"\n')
    with pytest.raises(EjecucionNoAutorizada) as error:
        asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert error.value.status_code == 403
    detalle = error.value.detalle
    assert detalle["hook"] == "post_message"
    assert "ask" in detalle["motivo"]
    assert "confirmacion" not in detalle
    assert "requiere_confirmacion" not in str(detalle)
    assert len(conversacion.enviados) == 1


def test_con_allow_el_mensaje_sale_y_la_respuesta_se_entrega(estado):
    servicio, conversacion = _servicio(
        'pre_message = "allow"\npost_message = "allow"\n'
    )
    asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    assert len(conversacion.enviados) == 1
    assert servicio.corridas == 1


def test_sin_correr_no_hay_respuesta_que_revisar(estado):
    """Un `run=False` solo añade el mensaje: `post_message` no tiene nada que parar."""
    servicio, conversacion = _servicio('post_message = "deny"\n')
    asyncio.run(servicio.send_message(MENSAJE_V1, run=False))
    assert len(conversacion.enviados) == 1
    assert servicio.corridas == 0


def test_la_misma_politica_para_v1_y_para_acp(estado):
    """La ruta OpenAI-compatible del vendor y una conversación ACP acaban en el mismo
    `send_message`: lo que frena una frena la otra, con el mismo motivo."""
    for mensaje in (MENSAJE_V1, MENSAJE_ACP):
        servicio, conversacion = _servicio('pre_message = "ask"\n')
        with pytest.raises(EjecucionNoAutorizada) as error:
            asyncio.run(servicio.send_message(mensaje, run=True))
        assert error.value.status_code == 409
        assert conversacion.enviados == []
    for mensaje in (MENSAJE_V1, MENSAJE_ACP):
        servicio, conversacion = _servicio('pre_message = "deny"\n')
        with pytest.raises(EjecucionNoAutorizada) as error:
            asyncio.run(servicio.send_message(mensaje, run=True))
        assert error.value.status_code == 403
        assert conversacion.enviados == []


def test_el_enganche_es_idempotente(estado):
    modulo = types.SimpleNamespace(EventService=EventService)
    gate_mensajes._envolver_mensajes(modulo)
    primera = modulo.EventService.send_message
    gate_mensajes._envolver_mensajes(modulo)
    assert modulo.EventService.send_message is primera


def test_el_detalle_del_409_viaja_como_json_por_el_socket(estado):
    """El mismo JSON de la ruta bash, para quien lo lee como texto."""
    servicio, _ = _servicio('pre_message = "ask"\n')
    with pytest.raises(EjecucionNoAutorizada) as error:
        asyncio.run(servicio.send_message(MENSAJE_V1, run=True))
    cuerpo = json.loads(str(error.value))
    assert cuerpo["confirmar"]["metodo"] == "POST"
    assert cuerpo["confirmar"]["ruta"].startswith("/api/confirmaciones/")
