"""The question of the agent is one more confirmation of the single tray (P-123).

The tray (`gate_ejecucion.Confirmaciones`) is where every confirmation of every
surface is born with the same id, the same single use and the same expiry
(P-044). A question of the agent travels through it too: what is checked here is
that it enters with its own origin and its options, that it is answered with the
chosen option —and with no other—, that the answer is bound to that question
(the answer of another question cannot close this one), that it is spent once,
that denying it or letting it expire leaves no answer behind, and that the
session mirror keeps the options so a restored question still offers them.

How the question is governed —the gate decides its action like any other— is
`test_gate_pregunta.py`'s subject: this one is the tray.
"""

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    CADUCIDAD_S,
    ORIGEN_PREGUNTA,
    Confirmaciones,
    _recurso_de_pregunta,
    decidir_accion,
)

PREGUNTA = "¿Seguimos con el plan A o con el B?"
OPCIONES = ("plan A", "plan B")


class Reloj:
    """El reloj de la bandeja, movido a mano: la caducidad se prueba sin esperar."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def adelantar(self, segundos: float) -> None:
        self.t += segundos


def _bandeja(reloj: Reloj) -> Confirmaciones:
    return Confirmaciones(caducidad_s=CADUCIDAD_S, reloj=reloj)


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def bandeja(reloj):
    return _bandeja(reloj)


# --- La pregunta entra en la bandeja única ----------------------------------


def test_la_pregunta_entra_con_su_origen_sus_opciones_y_su_plazo(bandeja):
    clave = bandeja.pedir_pregunta(PREGUNTA, OPCIONES, contexto="conversación c1")
    pendientes = [p for p in bandeja.pendientes() if p["origen"] == ORIGEN_PREGUNTA]
    assert len(pendientes) == 1
    entrada = pendientes[0]
    assert entrada["id"] == clave
    assert entrada["operacion"] == PREGUNTA
    assert entrada["opciones"] == list(OPCIONES)
    assert entrada["contexto"] == "conversación c1"
    assert 0 < entrada["caduca_en_s"] <= CADUCIDAD_S


def test_la_pregunta_lleva_la_huella_que_ata_la_respuesta_a_sus_argumentos(bandeja):
    huella = "a" * 32
    bandeja.pedir_pregunta(PREGUNTA, OPCIONES, huella=huella)
    assert bandeja.pendientes()[0]["huella"] == huella


def test_la_misma_pregunta_sin_responder_es_la_misma_pendiente(bandeja):
    primera = bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    assert bandeja.pedir_pregunta(PREGUNTA, OPCIONES) == primera


def test_los_demas_origenes_no_llevan_opciones(bandeja):
    bandeja.pedir("echo hola > uno.txt", "D:/trabajo")
    entrada = bandeja.pendientes()[0]
    assert "opciones" not in entrada


# --- Se responde con una opción de esa pregunta ------------------------------


def test_responder_con_una_opcion_de_la_pregunta_la_marca_respondida(bandeja):
    clave = bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    assert bandeja.responder(clave, "plan B") is True
    # Respondida, deja de esperar en la bandeja: no es una pendiente.
    assert bandeja.pregunta_pendiente(PREGUNTA) == ""
    assert bandeja.consumir_respuesta(PREGUNTA) == "plan B"


def test_la_respuesta_se_gasta_una_sola_vez(bandeja):
    clave = bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    bandeja.responder(clave, "plan A")
    assert bandeja.consumir_respuesta(PREGUNTA) == "plan A"
    assert bandeja.consumir_respuesta(PREGUNTA) == ""


def test_una_opcion_de_otra_pregunta_no_responde_esta(bandeja):
    clave = bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    otra = bandeja.pedir_pregunta("¿La borramos?", ("sí", "no"))
    assert bandeja.responder(clave, "sí") is False
    assert bandeja.responder(otra, "plan A") is False
    assert bandeja.consumir_respuesta(PREGUNTA) == ""
    assert bandeja.consumir_respuesta("¿La borramos?") == ""
    # Las dos siguen esperando su propia respuesta.
    assert bandeja.pregunta_pendiente(PREGUNTA) == clave
    assert bandeja.pregunta_pendiente("¿La borramos?") == otra


def test_la_respuesta_de_otra_pregunta_no_cierra_esta(bandeja):
    clave = bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    otra = bandeja.pedir_pregunta("¿La borramos?", ("sí", "no"))
    assert bandeja.responder(otra, "sí") is True
    assert bandeja.consumir_respuesta("¿La borramos?") == "sí"
    assert bandeja.pregunta_pendiente(PREGUNTA) == clave
    assert bandeja.consumir_respuesta(PREGUNTA) == ""


def test_sin_opcion_no_hay_respuesta_que_gastar(bandeja):
    bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    assert bandeja.consumir_respuesta(PREGUNTA) == ""
    assert bandeja.responder("inventada", "plan A") is False


# --- Negarla o dejarla expirar no deja ninguna respuesta ---------------------


def test_negarla_la_quita_y_no_deja_respuesta(bandeja):
    clave = bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    assert bandeja.rechazar(clave) is True
    assert bandeja.pregunta_pendiente(PREGUNTA) == ""
    assert bandeja.consumir_respuesta(PREGUNTA) == ""


def test_expirada_no_deja_respuesta(bandeja, reloj):
    bandeja.pedir_pregunta(PREGUNTA, OPCIONES)
    reloj.adelantar(CADUCIDAD_S + 1)
    assert bandeja.pregunta_pendiente(PREGUNTA) == ""
    assert bandeja.consumir_respuesta(PREGUNTA) == ""


# --- El espejo de la sesión conserva las opciones (P-118) --------------------


def test_el_espejo_de_la_sesion_conserva_las_opciones(bandeja, reloj):
    bandeja.pedir_pregunta(PREGUNTA, OPCIONES, contexto="conversación c1")
    entradas = bandeja.dump()
    assert len(entradas) == 1
    assert entradas[0]["opciones"] == list(OPCIONES)
    otra = _bandeja(Reloj())
    assert otra.restaurar(entradas) == 1
    entrada = otra.pendientes()[0]
    assert entrada["origen"] == ORIGEN_PREGUNTA
    assert entrada["opciones"] == list(OPCIONES)
    assert entrada["operacion"] == PREGUNTA
    clave = otra.pregunta_pendiente(PREGUNTA)
    assert otra.responder(clave, "plan A") is True
    assert otra.consumir_respuesta(PREGUNTA) == "plan A"


def test_una_entrada_restaurada_sin_opciones_no_es_una_pregunta(reloj):
    bandeja = _bandeja(reloj)
    puestas = bandeja.restaurar(
        [
            {
                "id": "x" * 16,
                "origen": ORIGEN_PREGUNTA,
                "comando": "una pregunta",
                "cwd": "",
                "caduca_en_s": 100,
                "operacion": "una pregunta",
                "contexto": "",
                "huella": "0" * 32,
                "detalle": {},
            }
        ]
    )
    assert puestas == 1
    pendiente = bandeja.pendientes()[0]
    assert "opciones" not in pendiente
    # Sin opciones no se puede responder: la bandeja no la deja pasar por
    # aprobada sin respuesta.
    assert bandeja.responder("x" * 16, "lo que sea") is False


# --- La puerta gobierna la acción de preguntar -------------------------------


class _Accion:
    def __init__(self, tool_name, id="a1", security_risk="UNKNOWN", **campos):
        self.tool_name = tool_name
        self.id = id
        self.security_risk = security_risk
        self.action = type("Accion", (), campos)()


class _Herramienta:
    def __init__(self, solo_lectura):
        self.annotations = type("Anotaciones", (), {"readOnlyHint": solo_lectura})()


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


def _lista(pregunta=PREGUNTA, tool_name="pregunta"):
    return {tool_name: _Herramienta(True)}, _Accion(tool_name, pregunta=pregunta)


def test_el_recurso_de_la_pregunta_es_su_nombre_y_su_texto():
    _, accion = _lista()
    assert _recurso_de_pregunta(accion) == ("pregunta", PREGUNTA)


def test_otra_herramienta_no_consume_la_regla_de_la_pregunta():
    _, accion = _lista(tool_name="terminal")
    assert _recurso_de_pregunta(accion) is None


def test_una_accion_sin_pregunta_no_aporta_recurso():
    _, accion = _lista()
    accion.action = type("Accion", (), {})()
    assert _recurso_de_pregunta(accion) is None


def test_la_puerta_puede_denegar_la_pregunta_en_cualquier_modo():
    herramientas, accion = _lista()
    for permiso in ("preguntar", "automatico", "bypass"):
        reglas = (Regla("pregunta", "*", "deny"),)
        decision = decidir_accion(
            herramientas, accion, _contexto(permiso, reglas=reglas)
        )
        assert decision.accion is Accion.DENEGAR


def test_una_pregunta_que_nombre_una_ruta_protegida_se_deniega():
    herramientas, accion = _lista(pregunta="¿borramos D:/estado/.env?")
    contexto = _contexto(rutas_protegidas=("D:/estado/.env",))
    decision = decidir_accion(herramientas, accion, contexto)
    assert decision.accion is Accion.DENEGAR


def test_sin_regla_el_modo_manda_como_con_el_resto():
    herramientas, accion = _lista()
    preguntar = decidir_accion(herramientas, accion, _contexto("preguntar"))
    assert preguntar.accion is Accion.CONFIRMAR
    automatico = decidir_accion(herramientas, accion, _contexto("automatico"))
    assert automatico.accion is Accion.PERMITIR
    bypass = decidir_accion(herramientas, accion, _contexto("bypass"))
    assert bypass.accion is Accion.PERMITIR


def test_una_regla_allow_dispara_la_confirmacion_que_pediria_el_modo():
    herramientas, accion = _lista()
    reglas = (Regla("pregunta", "*", "allow"),)
    decision = decidir_accion(
        herramientas, accion, _contexto("preguntar", reglas=reglas)
    )
    assert decision.accion is Accion.PERMITIR
