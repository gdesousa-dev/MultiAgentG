"""Las corridas sin nadie delante no esperan confirmaciones: se deniegan (P-103)."""

import pytest

from multiagentg.application.command_gate import ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    pasar_por_la_puerta,
    politica_para_conversacion_nueva,
)
from multiagentg.infrastructure.automatizaciones import politica


class _Accion:
    def __init__(self, id, comando):
        self.tool_name = "terminal"
        self.id = id
        self.security_risk = "UNKNOWN"
        self.action = type("A", (), {"command": comando})()


class _Estado:
    def __init__(self, carpeta):
        self.bloqueadas = {}
        self.execution_status = "idle"
        self.workspace = type("E", (), {"working_dir": str(carpeta)})()

    def block_action(self, id, motivo):
        self.bloqueadas[id] = motivo


class _Herramienta:
    annotations = None


HERRAMIENTAS = {"terminal": _Herramienta()}


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "estado"))
    (tmp_path / "estado").mkdir()
    raiz = tmp_path / "espacio" / "automation-runs"
    raiz.mkdir(parents=True)
    politica.registrar_raiz_de_corridas(raiz)
    yield tmp_path
    politica.retirar_raiz_de_corridas(raiz)


def _modo(estado, permiso):
    (estado / "estado" / "prefs.toml").write_text(
        f'[agent]\nmode = "build"\npermission = "{permiso}"\n', encoding="utf-8"
    )


def _corrida(estado):
    return estado / "espacio" / "automation-runs" / "abc12345-0000"


def test_la_carpeta_de_una_corrida_se_reconoce_y_las_demas_no(estado):
    assert politica.es_espacio_de_corrida(_corrida(estado))
    assert politica.es_espacio_de_corrida(_corrida(estado) / "sub")
    assert not politica.es_espacio_de_corrida(estado / "espacio")
    assert not politica.es_espacio_de_corrida(estado / "espacio" / "otra")
    assert not politica.es_espacio_de_corrida(
        str(estado / "espacio" / "automation-runs") + "-falsa"
    )
    assert not politica.es_espacio_de_corrida(None)
    assert not politica.es_espacio_de_corrida("")


def test_una_ruta_con_puntos_no_saca_a_una_carpeta_de_las_corridas(estado):
    fuera = estado / "espacio" / "automation-runs" / ".." / "otra"
    assert not politica.es_espacio_de_corrida(fuera)


def test_en_modo_preguntar_una_corrida_deniega_en_vez_de_esperar(estado):
    _modo(estado, "preguntar")
    state = _Estado(_corrida(estado))
    pide = pasar_por_la_puerta(HERRAMIENTAS, state, [_Accion("a", "touch x")], "E")
    assert pide is False
    assert state.execution_status == "idle"
    assert state.bloqueadas["a"] == politica.MOTIVO_SIN_SUPERVISION


def test_la_misma_accion_fuera_de_una_corrida_sigue_pidiendo_confirmacion(estado):
    _modo(estado, "preguntar")
    state = _Estado(estado / "proyecto")
    pide = pasar_por_la_puerta(HERRAMIENTAS, state, [_Accion("a", "touch x")], "E")
    assert pide is True
    assert state.execution_status == "E"
    assert state.bloqueadas == {}


def test_lo_denegado_por_las_reglas_sigue_denegado_con_su_motivo(estado):
    _modo(estado, "bypass")
    state = _Estado(_corrida(estado))
    pasar_por_la_puerta(HERRAMIENTAS, state, [_Accion("a", "rm x")], "E")
    assert "a" in state.bloqueadas
    assert state.bloqueadas["a"] != politica.MOTIVO_SIN_SUPERVISION


def test_lo_permitido_se_ejecuta_en_una_corrida(estado):
    _modo(estado, "bypass")
    state = _Estado(_corrida(estado))
    pide = pasar_por_la_puerta(HERRAMIENTAS, state, [_Accion("a", "touch y")], "E")
    assert pide is False
    assert state.bloqueadas == {}


def test_una_conversacion_de_corrida_no_nace_con_siempre_confirmar():
    contexto = ContextoDePuerta(
        agente=AgentMode.BUILD, permiso=PermissionMode.PREGUNTAR
    )
    pedida = object()
    assert (
        politica_para_conversacion_nueva(pedida, contexto, sin_supervision=True)
        is pedida
    )
