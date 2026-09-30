"""La puerta aplicada a las acciones del agente, sin el vendor.

El agente real (con el vendor y un modelo falso) se prueba de extremo a extremo
en `test_vendor_conversacion.py`. Aquí, con dobles que solo tienen los atributos
que lee la puerta, el reparto fino: qué pasa con el terminal, con el editor de
ficheros, con las herramientas de solo lectura y con lo desconocido.
"""

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
)
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    agente_sin_efectos,
    decidir_accion,
    pasar_por_la_puerta,
)


class _Accion:
    def __init__(self, tool_name, id="a1", security_risk="UNKNOWN", **campos):
        self.tool_name = tool_name
        self.id = id
        self.security_risk = security_risk
        self.action = type("Accion", (), campos)()


class _Herramienta:
    def __init__(self, solo_lectura):
        self.annotations = type("Anotaciones", (), {"readOnlyHint": solo_lectura})()


class _Estado:
    def __init__(self):
        self.bloqueadas = {}
        self.execution_status = "idle"

    def block_action(self, id, motivo):
        self.bloqueadas[id] = motivo


HERRAMIENTAS = {
    "terminal": _Herramienta(False),
    "file_editor": _Herramienta(False),
    "grep": _Herramienta(True),
    "browser": _Herramienta(False),
}


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
@pytest.mark.parametrize("comando", ["ls", "touch x", "rm x", "git status", "a | sh"])
def test_un_comando_del_terminal_se_decide_igual_que_en_la_ruta_bash(comando, permiso):
    contexto = _contexto(permiso)
    accion = _Accion("terminal", command=comando)
    assert decidir_accion(HERRAMIENTAS, accion, contexto) == decidir_comando(
        comando, contexto
    )


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_leer_el_env_con_el_editor_se_niega_en_todos_los_modos(permiso):
    accion = _Accion("file_editor", command="view", path="/p/.env")
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto(permiso))
    assert decision.accion is Accion.DENEGAR


def test_el_editor_lee_sin_preguntar_por_la_regla_y_edita_preguntando():
    ver = _Accion("file_editor", command="view", path="/p/src/a.py")
    editar = _Accion("file_editor", command="str_replace", path="/p/src/a.py")
    assert decidir_accion(HERRAMIENTAS, ver, _contexto()).accion is Accion.PERMITIR
    assert decidir_accion(HERRAMIENTAS, editar, _contexto()).accion is Accion.CONFIRMAR
    assert (
        decidir_accion(HERRAMIENTAS, editar, _contexto("bypass")).accion
        is Accion.PERMITIR
    )


def test_en_plan_el_editor_solo_puede_ver():
    plan = _contexto("bypass", agente="plan")
    ver = _Accion("file_editor", command="view", path="/p/src/a.py")
    crear = _Accion("file_editor", command="create", path="/p/src/a.py")
    assert decidir_accion(HERRAMIENTAS, ver, plan).accion is Accion.PERMITIR
    assert decidir_accion(HERRAMIENTAS, crear, plan).accion is Accion.DENEGAR


@pytest.mark.parametrize("herramienta", ["planning_file_editor", "task_tracker"])
def test_en_plan_el_agente_puede_escribir_el_plan_y_las_tareas(herramienta):
    # El planificador de la interfaz escribe PLAN.md con `planning_file_editor`:
    # si el modo plan lo negara, dejaría de funcionar justo en el modo plan.
    plan = _contexto("bypass", agente="plan")
    accion = _Accion(herramienta)
    herramientas = {herramienta: _Herramienta(False)}
    assert decidir_accion(herramientas, accion, plan).accion is Accion.PERMITIR
    assert (
        decidir_accion(herramientas, accion, _contexto("bypass", agente="plan")).accion
        is Accion.PERMITIR
    )


def test_fuera_del_modo_plan_el_planificador_sigue_la_regla_del_modo():
    accion = _Accion("planning_file_editor")
    herramientas = {"planning_file_editor": _Herramienta(False)}
    assert decidir_accion(herramientas, accion, _contexto()).accion is Accion.CONFIRMAR
    assert (
        decidir_accion(herramientas, accion, _contexto("bypass")).accion
        is Accion.PERMITIR
    )


def test_las_herramientas_de_solo_lectura_pasan_con_automatico_y_las_demas_piden():
    auto = _contexto("automatico")
    buscar = decidir_accion(HERRAMIENTAS, _Accion("grep"), auto)
    assert buscar.accion is Accion.PERMITIR
    navegar = decidir_accion(HERRAMIENTAS, _Accion("browser"), auto)
    assert navegar.accion is Accion.CONFIRMAR
    declarada_baja = _Accion("browser", security_risk="LOW")
    assert decidir_accion(HERRAMIENTAS, declarada_baja, auto).accion is Accion.PERMITIR


def test_una_herramienta_desconocida_no_rompe_la_puerta():
    decision = decidir_accion({}, _Accion("inventada"), _contexto())
    assert decision.accion is Accion.CONFIRMAR


def test_un_riesgo_declarado_que_no_existe_se_trata_como_desconocido():
    accion = _Accion("browser", security_risk="ENORME")
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto("automatico"))
    assert decision.accion is Accion.CONFIRMAR


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _modo(estado, permiso, agente="build"):
    (estado / "prefs.toml").write_text(
        f'[agent]\nmode = "{agente}"\npermission = "{permiso}"\n', encoding="utf-8"
    )


def test_la_tanda_bloquea_lo_denegado_y_pide_si_algo_lo_necesita(estado):
    _modo(estado, "automatico")
    state = _Estado()
    acciones = [
        _Accion("terminal", id="uno", command="rm x"),
        _Accion("terminal", id="dos", command="touch y"),
        _Accion("terminal", id="tres", command="ls"),
    ]
    assert pasar_por_la_puerta(HERRAMIENTAS, state, acciones, "ESPERA") is True
    assert list(state.bloqueadas) == ["uno"]
    assert "deniega" in state.bloqueadas["uno"]
    assert state.execution_status == "ESPERA"


def test_la_tanda_que_solo_tiene_denegados_bloquea_y_no_pide(estado):
    _modo(estado, "bypass")
    state = _Estado()
    acciones = [_Accion("terminal", id="uno", command="rm x")]
    assert pasar_por_la_puerta(HERRAMIENTAS, state, acciones, "ESPERA") is False
    assert list(state.bloqueadas) == ["uno"]
    assert state.execution_status == "idle"


def test_la_tanda_de_lo_permitido_no_toca_el_estado(estado):
    _modo(estado, "automatico")
    state = _Estado()
    acciones = [_Accion("terminal", id="uno", command="ls")]
    assert pasar_por_la_puerta(HERRAMIENTAS, state, acciones, "ESPERA") is False
    assert state.bloqueadas == {}
    assert state.execution_status == "idle"


@pytest.mark.parametrize("nombre", ["finish", "think"])
def test_finish_o_think_solos_no_piden_nunca(estado, nombre):
    _modo(estado, "preguntar")
    state = _Estado()
    assert pasar_por_la_puerta({}, state, [_Accion(nombre)], "ESPERA") is False
    assert state.execution_status == "idle"


def test_finish_acompanado_si_pasa_por_la_puerta(estado):
    _modo(estado, "preguntar")
    state = _Estado()
    acciones = [_Accion("finish", id="a"), _Accion("terminal", id="b", command="ls")]
    assert pasar_por_la_puerta(HERRAMIENTAS, state, acciones, "ESPERA") is True


def test_sin_acciones_no_hay_nada_que_decidir(estado):
    assert pasar_por_la_puerta({}, _Estado(), [], "ESPERA") is False


# Un agente que no puede cambiar nada (el planificador de la interfaz: busca y
# escribe PLAN.md) no tiene nada que confirmar; si no, con `preguntar` (el modo
# por defecto) se quedaría esperando unos botones que su pantalla no tiene.

PLANIFICADOR = {
    "glob": _Herramienta(True),
    "grep": _Herramienta(True),
    "planning_file_editor": _Herramienta(False),
    "finish": _Herramienta(True),
    "think": _Herramienta(True),
}


def test_los_nombres_de_un_agente_sin_efectos():
    assert agente_sin_efectos(["glob", "grep", "planning_file_editor"])
    assert agente_sin_efectos([])
    assert not agente_sin_efectos(["glob", "terminal"])
    assert not agente_sin_efectos(["file_editor"])
    assert not agente_sin_efectos(["un_tool_de_mcp"])


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_un_agente_sin_efectos_no_pide_confirmacion_en_ningun_modo(estado, permiso):
    _modo(estado, permiso)
    state = _Estado()
    acciones = [_Accion("grep", id="a"), _Accion("planning_file_editor", id="b")]
    assert pasar_por_la_puerta(PLANIFICADOR, state, acciones, "ESPERA") is False
    assert state.execution_status == "idle"
    assert state.bloqueadas == {}


def test_un_agente_sin_efectos_sigue_bajo_el_hook_pre_tool_en_deny(estado):
    _modo(estado, "preguntar")
    (estado / "hooks.toml").write_text('pre_tool = "deny"\n', encoding="utf-8")
    state = _Estado()
    acciones = [_Accion("grep", id="a"), _Accion("planning_file_editor", id="b")]
    assert pasar_por_la_puerta(PLANIFICADOR, state, acciones, "ESPERA") is False
    assert sorted(state.bloqueadas) == ["a", "b"]


def test_un_agente_sin_efectos_en_plan_puede_escribir_el_plan(estado):
    _modo(estado, "preguntar", agente="plan")
    state = _Estado()
    acciones = [_Accion("planning_file_editor", id="b")]
    assert pasar_por_la_puerta(PLANIFICADOR, state, acciones, "ESPERA") is False
    assert state.bloqueadas == {}


def test_basta_una_herramienta_con_efectos_para_que_se_pida(estado):
    _modo(estado, "preguntar")
    state = _Estado()
    herramientas = {**PLANIFICADOR, "terminal": _Herramienta(False)}
    acciones = [_Accion("grep", id="a")]
    assert pasar_por_la_puerta(herramientas, state, acciones, "ESPERA") is True
