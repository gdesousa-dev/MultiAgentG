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
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    agente_sin_efectos,
    decidir_accion,
    es_tecla,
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
    def __init__(self, working_dir=None):
        self.bloqueadas = {}
        self.execution_status = "idle"
        self.workspace = type("Espacio", (), {"working_dir": working_dir})()

    def block_action(self, id, motivo):
        self.bloqueadas[id] = motivo


HERRAMIENTAS = {
    "terminal": _Herramienta(False),
    "file_editor": _Herramienta(False),
    "grep": _Herramienta(True),
    "glob": _Herramienta(True),
    "apply_patch": _Herramienta(False),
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
    assert navegar.accion is Accion.PERMITIR
    alta = _Accion("browser", security_risk="HIGH")
    assert decidir_accion(HERRAMIENTAS, alta, auto).accion is Accion.CONFIRMAR
    declarada_baja = _Accion("browser", security_risk="LOW")
    assert decidir_accion(HERRAMIENTAS, declarada_baja, auto).accion is Accion.PERMITIR


# Las teclas al proceso en marcha no son comandos (P-042)


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
@pytest.mark.parametrize(
    "tecla", ["C-c", "C-d", "C-z", "C-C", "ENTER", "UP", "DOWN", "TAB", "ESC", "BS"]
)
def test_una_tecla_al_proceso_en_marcha_no_es_un_comando(tecla, permiso):
    accion = _Accion("terminal", command=tecla, is_input=True)
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto(permiso))
    assert decision.accion is Accion.PERMITIR
    assert "no es un comando" in decision.motivo


def test_la_misma_tecla_sin_is_input_si_es_un_comando():
    accion = _Accion("terminal", command="C-c")
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto("preguntar"))
    assert decision.accion is Accion.CONFIRMAR


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        # El texto puede quedarse en el terminal y ejecutarse cuando el proceso
        # en marcha termine: sigue siendo un comando, con sus reglas.
        ("touch x", Accion.CONFIRMAR),
        ("y", Accion.CONFIRMAR),
        ("rm x", Accion.DENEGAR),
        ("C-c; rm x", Accion.DENEGAR),
        ("C-cc", Accion.CONFIRMAR),
    ],
)
def test_el_texto_al_proceso_en_marcha_sigue_siendo_un_comando(entrada, esperado):
    accion = _Accion("terminal", command=entrada, is_input=True)
    assert decidir_accion(HERRAMIENTAS, accion, _contexto()).accion is esperado


def test_una_tecla_tambien_obedece_al_hook_pre_tool():
    accion = _Accion("terminal", command="C-c", is_input=True)
    bloqueada = decidir_accion(
        HERRAMIENTAS, accion, _contexto("bypass", pre_tool="deny")
    )
    assert bloqueada.accion is Accion.DENEGAR
    pregunta = decidir_accion(HERRAMIENTAS, accion, _contexto("bypass", pre_tool="ask"))
    assert pregunta.accion is Accion.CONFIRMAR


def test_es_tecla():
    assert es_tecla("C-c") and es_tecla(" C-d ") and es_tecla("ENTER")
    assert not es_tecla("C-cc") and not es_tecla("enter now") and not es_tecla("")
    assert not es_tecla("ls")


# Las herramientas con ruta aportan su ruta a las reglas (P-042)

PARCHE = (
    "*** Begin Patch\n"
    "*** Update File: src/a.py\n"
    "@@\n-x\n+y\n"
    "*** Add File: src/b.py\n+nuevo\n"
    "*** Delete File: src/c.py\n"
    "*** End Patch"
)


def _parche(*lineas):
    return "*** Begin Patch\n" + "\n".join(lineas) + "\n*** End Patch"


def test_apply_patch_es_un_edit_como_el_editor_de_ficheros():
    accion = _Accion("apply_patch", patch=PARCHE)
    assert decidir_accion(HERRAMIENTAS, accion, _contexto()).accion is Accion.CONFIRMAR
    assert (
        decidir_accion(HERRAMIENTAS, accion, _contexto("bypass")).accion
        is Accion.PERMITIR
    )


@pytest.mark.parametrize(
    "linea",
    [
        "*** Update File: prod/config.toml",
        "*** Add File: prod/nuevo.toml",
        "*** Delete File: prod/config.toml",
        "*** Move to: prod/movido.toml",
    ],
)
@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_una_regla_edit_deny_niega_el_parche_en_todos_los_modos(linea, permiso):
    reglas = (Regla("edit", "prod/*", "deny"),)
    parche = _parche("*** Update File: src/a.py", "@@", "-x", "+y", linea)
    accion = _Accion("apply_patch", patch=parche)
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto(permiso, reglas=reglas))
    assert decision.accion is Accion.DENEGAR
    assert "prod/" in decision.motivo


def test_un_parche_solo_se_dispensa_si_se_dispensan_todos_sus_ficheros():
    reglas = (Regla("edit", "src/*", "allow"),)
    dentro = _Accion("apply_patch", patch=_parche("*** Add File: src/a.py", "+x"))
    fuera = _Accion(
        "apply_patch",
        patch=_parche("*** Add File: src/a.py", "+x", "*** Add File: otro/b.py", "+y"),
    )
    assert (
        decidir_accion(HERRAMIENTAS, dentro, _contexto(reglas=reglas)).accion
        is Accion.PERMITIR
    )
    assert (
        decidir_accion(HERRAMIENTAS, fuera, _contexto(reglas=reglas)).accion
        is Accion.CONFIRMAR
    )


def test_en_plan_no_se_puede_aplicar_un_parche():
    plan = _contexto("bypass", agente="plan")
    accion = _Accion("apply_patch", patch=PARCHE)
    assert decidir_accion(HERRAMIENTAS, accion, plan).accion is Accion.DENEGAR


@pytest.mark.parametrize("herramienta", ["grep", "glob"])
@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
def test_grep_y_glob_con_ruta_obedecen_las_reglas_read(herramienta, permiso):
    # Gana la ÚLTIMA regla que coincide: el deny va después del allow general.
    reglas = (Regla("read", "*", "allow"), Regla("read", "/p/secreto/*", "deny"))
    contexto = _contexto(permiso, reglas=reglas)
    negada = _Accion(herramienta, pattern="x", path="/p/secreto/datos")
    assert decidir_accion(HERRAMIENTAS, negada, contexto).accion is Accion.DENEGAR
    permitida = _Accion(herramienta, pattern="x", path="/p/src")
    assert decidir_accion(HERRAMIENTAS, permitida, contexto).accion is Accion.PERMITIR


def test_grep_sin_ruta_sigue_como_una_herramienta_de_solo_lectura():
    auto = _contexto("automatico")
    assert decidir_accion(HERRAMIENTAS, _Accion("grep"), auto).accion is Accion.PERMITIR
    assert (
        decidir_accion(HERRAMIENTAS, _Accion("grep", path=None), _contexto()).accion
        is Accion.CONFIRMAR
    )


def test_una_herramienta_desconocida_no_rompe_la_puerta():
    decision = decidir_accion({}, _Accion("inventada"), _contexto())
    assert decision.accion is Accion.CONFIRMAR


def test_un_riesgo_declarado_que_no_existe_se_trata_como_desconocido():
    accion = _Accion("browser", security_risk="ENORME")
    decision = decidir_accion(HERRAMIENTAS, accion, _contexto("automatico"))
    assert decision.accion is Accion.PERMITIR
    assert decision.riesgo is SecurityRisk.UNKNOWN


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
        _Accion("terminal", id="dos", command="kubectl delete pod y"),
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


# El `.env` del estado (el token) no lo toca ninguna herramienta (P-041)

HOGAR = "/home/yo"
TOKEN = HOGAR + "/.multiagentg/.env"


def _protegido(permiso="preguntar"):
    return _contexto(permiso, reglas=(), rutas_protegidas=(TOKEN,))


@pytest.mark.parametrize("permiso", ["preguntar", "automatico", "bypass"])
@pytest.mark.parametrize(
    "accion",
    [
        _Accion("file_editor", command="view", path=TOKEN),
        _Accion("file_editor", command="str_replace", path=TOKEN),
        _Accion("file_editor", command="create", path=TOKEN),
        _Accion("apply_patch", patch="*** Begin Patch\n*** Update File: " + TOKEN),
        _Accion("grep", pattern="a", path=TOKEN),
        _Accion("glob", pattern="*", path=TOKEN),
    ],
)
def test_ninguna_herramienta_toca_el_env_del_estado_en_ningun_modo(accion, permiso):
    decision = decidir_accion(HERRAMIENTAS, accion, _protegido(permiso))
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


def test_las_herramientas_siguen_leyendo_lo_que_no_es_el_env_del_estado():
    ver = _Accion("file_editor", command="view", path=HOGAR + "/w/a.py")
    assert decidir_accion(HERRAMIENTAS, ver, _protegido("bypass")).accion is (
        Accion.PERMITIR
    )


def test_la_ruta_relativa_de_una_herramienta_usa_el_cwd():
    accion = _Accion("grep", pattern="a", path="../.multiagentg/.env")
    sin = decidir_accion(HERRAMIENTAS, accion, _protegido("bypass"))
    con = decidir_accion(HERRAMIENTAS, accion, _protegido("bypass"), HOGAR + "/w")
    assert sin.accion is Accion.PERMITIR
    assert con.accion is Accion.DENEGAR


def test_el_terminal_usa_el_cwd_para_llegar_al_token():
    accion = _Accion("terminal", command="cat ../.multiagentg/.env")
    sin = decidir_accion(HERRAMIENTAS, accion, _protegido("bypass"))
    con = decidir_accion(HERRAMIENTAS, accion, _protegido("bypass"), HOGAR + "/w")
    assert sin.accion is Accion.PERMITIR
    assert con.accion is Accion.DENEGAR


def _sin_la_regla_del_env(estado):
    # Solo queda `read * allow`: lo único que protege el `.env` es la ruta protegida.
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "read"\npatron = "*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )


def test_la_tanda_usa_el_espacio_de_trabajo_como_cwd(estado):
    _modo(estado, "bypass")
    _sin_la_regla_del_env(estado)
    state = _Estado(working_dir=str(estado / "workspace"))
    acciones = [_Accion("terminal", id="uno", command="cat ../.env")]
    assert pasar_por_la_puerta(HERRAMIENTAS, state, acciones, "ESPERA") is False
    assert list(state.bloqueadas) == ["uno"]
    assert "protegida" in state.bloqueadas["uno"]


def test_la_tanda_sin_espacio_de_trabajo_no_rompe(estado):
    _modo(estado, "bypass")
    _sin_la_regla_del_env(estado)
    state = _Estado(working_dir=None)
    acciones = [_Accion("terminal", id="uno", command="cat ../.env")]
    assert pasar_por_la_puerta(HERRAMIENTAS, state, acciones, "ESPERA") is False
    assert state.bloqueadas == {}
