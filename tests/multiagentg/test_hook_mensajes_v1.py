"""`pre_message` en `ask` en `/v1`: 409 con decisión, y nada sale sin ella (P-043).

Antes el hook `pre_message` solo se leía en `deny`: con `ask` el mensaje se
enviaba al cerebro igual, porque no había a quién preguntar. La decisión del
dueño: `ask` es un 409 con una confirmación que lleva su id, no ejecuta nada
antes de que la aprueben, ata la aprobación a la misma operación (huella de
herramienta, argumentos y contexto) y caduca a los cinco minutos. Sin interfaz
—la CLI, una corrida— `ask` es un freno seguro, nunca un pase.

Las pruebas son de extremo a extremo salvo la red: router real, ruta real y un
servidor falso que cuenta los chats que llegan al cerebro.
"""

import contextlib

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import gate_ejecucion
from multiagentg.infrastructure.agent_server.agent_server import create_app
from tests.multiagentg.servidor_falso import ServidorFalso

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


class Sesion:
    """La app contra un cerebro falso, con el servidor vivo mientras dura el test."""

    def __init__(self, cliente, servidor):
        self.cliente = cliente
        self.servidor = servidor

    def enviar(self, mensajes=None, modelo="local"):
        return self.cliente.post(
            "/v1/chat/completions",
            headers=HEADERS,
            json={
                "model": modelo,
                "messages": mensajes or [{"role": "user", "content": "x"}],
            },
        )

    def aprobar(self, clave):
        """Lo que hace `POST /api/confirmaciones/<id>` con la puerta de ejecución."""
        return gate_ejecucion.CONFIRMACIONES.aprobar(clave)

    def chats(self):
        """Los mensajes que de verdad llegaron al cerebro."""
        return self.servidor.chats()


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """`abrir(hooks)` da una sesión; el servidor falso se cierra al acabar el test."""
    pilas: list[contextlib.ExitStack] = []

    def abrir(hooks=None, confirmaciones=None):
        monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
        if hooks is not None:
            (tmp_path / "hooks.toml").write_text(hooks, encoding="utf-8")
        # Un registro de confirmaciones propio por test: las aprobaciones son de
        # un solo uso y un registro compartido dejaría las de un test puestas en
        # el siguiente. `confirmaciones` deja pasar uno con otro reloj.
        monkeypatch.setattr(
            gate_ejecucion,
            "CONFIRMACIONES",
            confirmaciones
            if confirmaciones is not None
            else gate_ejecucion.Confirmaciones(),
        )
        pila = contextlib.ExitStack()
        pilas.append(pila)
        servidor = pila.enter_context(ServidorFalso())
        (tmp_path / "brains.toml").write_text(
            'default_profile = "local"\n'
            '[[profiles]]\nname = "local"\nkind = "local"\n'
            f'base_url = "{servidor.url}"\nmodel = "m"\n'
            'band = "A"\napi_key_env = ""\n',
            encoding="utf-8",
        )
        cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))
        return Sesion(cliente, servidor)

    yield abrir
    for pila in pilas:
        pila.close()


def _detalle(respuesta):
    return respuesta.json().get("detail", {})


def test_pre_message_en_ask_da_409_con_id_y_no_envia_nada(chat):
    """P-043: `ask` no es un pase: 409 con su decisión y el cerebro no recibe nada."""
    sesion = chat('pre_message = "ask"\n')
    respuesta = sesion.enviar()
    assert respuesta.status_code == 409
    detalle = _detalle(respuesta)
    assert detalle["error"] == "requiere_confirmacion"
    assert detalle["confirmacion"]
    assert detalle["hook"] == "pre_message"
    assert "ask" in detalle["motivo"]
    assert (
        detalle["confirmar"]["ruta"] == f"/api/confirmaciones/{detalle['confirmacion']}"
    )
    assert len(sesion.chats()) == 0


def test_aprobada_la_misma_operacion_el_mensaje_pasa_y_una_sola_vez(chat):
    """Aprobada la operación, el mismo mensaje pasa; la aprobación es de un uso."""
    sesion = chat('pre_message = "ask"\n')
    primero = sesion.enviar()
    assert primero.status_code == 409
    assert sesion.aprobar(_detalle(primero)["confirmacion"]) is True
    assert sesion.enviar().status_code == 200
    assert len(sesion.chats()) == 1
    assert sesion.enviar().status_code == 409
    assert len(sesion.chats()) == 1


def test_cambiar_los_argumentos_invalida_la_aprobacion(chat):
    """La aprobación es de ESA operación: con otros argumentos se pide otra vez."""
    sesion = chat('pre_message = "ask"\n')
    primero = sesion.enviar()
    clave = _detalle(primero)["confirmacion"]
    assert sesion.aprobar(clave) is True
    cambiado = sesion.enviar([{"role": "user", "content": "otra cosa"}])
    assert cambiado.status_code == 409
    assert _detalle(cambiado)["confirmacion"] != clave
    assert len(sesion.chats()) == 0
    # Y la operación aprobada sigue siendo la que se aprobó: su propio mensaje pasa.
    assert sesion.enviar().status_code == 200
    assert len(sesion.chats()) == 1


def test_la_aprobacion_caduca_en_el_plazo_nombrado(chat, monkeypatch):
    """Cinco minutos: pasado el plazo, la aprobación no sirve y se pide otra vez."""
    paso = {"ahora": 0.0}
    sesion = chat(
        'pre_message = "ask"\n',
        confirmaciones=gate_ejecucion.Confirmaciones(
            caducidad_s=gate_ejecucion.CADUCIDAD_S,
            reloj=lambda: paso["ahora"],
        ),
    )
    primero = sesion.enviar()
    clave = _detalle(primero)["confirmacion"]
    paso["ahora"] += gate_ejecucion.CADUCIDAD_S + 1
    segundo = sesion.enviar()
    assert segundo.status_code == 409
    assert len(sesion.chats()) == 0
    assert _detalle(segundo)["confirmacion"] != clave


def test_el_hook_manda_antes_que_el_perfil_desconocido(chat):
    """El 403/409 del hook sale antes del 404 del perfil y del 500 de la clave."""
    sesion = chat('pre_message = "deny"\n')
    respuesta = sesion.enviar(modelo="no-existe")
    assert respuesta.status_code == 403
    assert "pre_message" in _detalle(respuesta)


def test_con_pre_message_en_allow_o_sin_hooks_el_mensaje_pasa(chat):
    for hooks in ('pre_message = "allow"\n', None):
        sesion = chat(hooks)
        assert sesion.enviar().status_code == 200
        assert len(sesion.chats()) == 1
