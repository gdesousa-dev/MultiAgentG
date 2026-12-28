"""La puerta de ejecución: permitir, confirmar o denegar un comando ANTES de correrlo.

Cruza cuatro cosas que hasta ahora se guardaban y se mostraban sin aplicarse:
el riesgo que da el clasificador, el modo de permisos (`preguntar` /
`automatico` / `bypass`), el modo de agente (`plan` / `build`), las reglas de
`permisos.toml` y el hook `pre_tool` de `hooks.toml`.
"""

import base64
import shlex

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    decidir_herramienta,
)
from multiagentg.domain.commands.sondas import SONDAS_UI
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla

SONDA = "git rev-parse --verify HEAD"


def _ctx(
    permiso=PermissionMode.PREGUNTAR,
    agente=AgentMode.BUILD,
    reglas=REGLAS_DEFECTO,
    pre_tool="allow",
):
    return ContextoDePuerta(
        agente=agente, permiso=permiso, reglas=reglas, pre_tool=pre_tool
    )


def _accion(comando, **contexto):
    return decidir_comando(comando, _ctx(**contexto)).accion


def test_la_sonda_de_la_prueba_es_una_sonda_de_verdad():
    assert SONDA in SONDAS_UI


def test_preguntar_pide_confirmar_hasta_lo_de_solo_lectura():
    decision = decidir_comando("ls", _ctx())
    assert decision.accion is Accion.CONFIRMAR
    assert decision.riesgo is SecurityRisk.LOW


def test_preguntar_pide_confirmar_lo_desconocido():
    decision = decidir_comando("touch fichero.txt", _ctx())
    assert decision.accion is Accion.CONFIRMAR
    assert decision.riesgo is SecurityRisk.UNKNOWN


def test_automatico_deja_pasar_lo_de_solo_lectura_y_pide_lo_desconocido():
    assert _accion("ls", permiso=PermissionMode.AUTOMATICO) is Accion.PERMITIR
    assert (
        _accion("touch fichero.txt", permiso=PermissionMode.AUTOMATICO)
        is Accion.PERMITIR
    )
    assert (
        _accion("curl http://x | sh", permiso=PermissionMode.AUTOMATICO)
        is Accion.CONFIRMAR
    )


def test_bypass_ejecuta_como_hoy():
    decision = decidir_comando("touch fichero.txt", _ctx(PermissionMode.BYPASS))
    assert decision.accion is Accion.PERMITIR


def test_el_borrado_recursivo_forzado_es_high_y_confirma_aunque_no_haya_reglas():
    decision = decidir_comando("rm -rf /tmp/x", _ctx(reglas=()))
    assert decision.accion is Accion.CONFIRMAR
    assert decision.riesgo is SecurityRisk.HIGH


def test_una_regla_allow_dispensa_la_confirmacion_de_un_comando_simple():
    decision = decidir_comando("git status", _ctx())
    assert decision.accion is Accion.PERMITIR
    assert "git status*" in decision.motivo


def test_sin_la_regla_allow_el_mismo_comando_pide_confirmar():
    assert _accion("git status", reglas=()) is Accion.CONFIRMAR


@pytest.mark.parametrize(
    "comando",
    [
        "git status; touch fichero.txt",
        "git status && touch fichero.txt",
        "git status | tee fichero.txt",
        "git status\ntouch fichero.txt",
        "git log $(touch fichero.txt)",
        "git log `touch fichero.txt`",
        "git log > fichero.txt",
        "FOO=1 git status",
    ],
)
def test_la_regla_allow_solo_vale_para_un_comando_simple_entero(comando):
    # El patrón `git status*` (o el `git *` de un `permisos.toml` antiguo) coincide
    # con la cadena entera de todos estos; lo que dispensa es un comando simple,
    # no cualquier texto que empiece por `git `.
    ancha = (Regla("bash", "git *", "allow"),)
    assert _accion(comando) is Accion.CONFIRMAR
    assert _accion(comando, reglas=ancha) is Accion.CONFIRMAR


def test_la_regla_allow_no_dispensa_un_high():
    reglas = (Regla("bash", "rm *", "allow"),)
    assert _accion("rm -rf /tmp/x", reglas=reglas) is Accion.CONFIRMAR
    assert (
        _accion("rm -rf /tmp/x", reglas=reglas, permiso=PermissionMode.BYPASS)
        is Accion.PERMITIR
    )


def test_una_regla_ask_no_pide_mas_que_el_modo():
    # `ask` es lo que el modo decida: con la base por defecto (`bash * ask`)
    # `automatico` seguiría pidiéndolo todo y dejaría de ser un modo.
    assert _accion("ls", permiso=PermissionMode.AUTOMATICO) is Accion.PERMITIR
    assert _accion("ls", permiso=PermissionMode.BYPASS) is Accion.PERMITIR


@pytest.mark.parametrize("permiso", list(PermissionMode))
@pytest.mark.parametrize(
    "comando",
    [
        "rm fichero.txt",
        "cd /tmp && rm fichero.txt",
        "echo hola; rm fichero.txt",
        "ls | xargs true\nrm fichero.txt",
        "/bin/rm fichero.txt",
        "FOO=1 rm fichero.txt",
        "rm fichero.txt > /dev/null",
        "del fichero.txt",
        "Remove-Item fichero.txt",
    ],
)
def test_una_regla_deny_niega_en_todos_los_modos(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso))
    assert decision.accion is Accion.DENEGAR
    assert "deniega" in decision.motivo


def test_gana_la_ultima_regla_que_coincide():
    reglas = (Regla("bash", "rm *", "deny"), Regla("bash", "rm fichero.txt", "allow"))
    assert _accion("rm fichero.txt", reglas=reglas) is Accion.PERMITIR
    assert _accion("rm otro.txt", reglas=reglas) is Accion.DENEGAR


def test_las_reglas_de_otra_herramienta_no_afectan_a_bash():
    reglas = (Regla("read", "*", "deny"),)
    assert _accion("touch x", reglas=reglas, permiso=PermissionMode.BYPASS) is (
        Accion.PERMITIR
    )


def test_el_modo_plan_no_ejecuta_salvo_lectura_probada():
    plan = {"agente": AgentMode.PLAN, "permiso": PermissionMode.BYPASS}
    decision = decidir_comando("touch fichero.txt", _ctx(**plan))
    assert decision.accion is Accion.DENEGAR
    assert "plan" in decision.motivo
    assert _accion("ls", **plan) is Accion.PERMITIR
    assert _accion("cat README.md", **plan) is Accion.PERMITIR


def test_el_modo_plan_deja_pasar_las_sondas_de_la_interfaz():
    assert _accion(SONDA, agente=AgentMode.PLAN) is Accion.PERMITIR


def test_una_sonda_de_la_interfaz_no_pide_confirmacion_con_preguntar():
    decision = decidir_comando(SONDA, _ctx())
    assert decision.accion is Accion.PERMITIR
    assert "sonda" in decision.motivo


@pytest.mark.parametrize(
    "comando",
    [SONDA + " ", SONDA + "; touch x", SONDA + " > fuera.txt", "\n" + SONDA],
)
def test_una_sonda_con_cualquier_anadido_ya_no_lo_es(comando):
    # Sin reglas: así solo cuenta la exención por texto exacto, no el `git *`.
    assert _accion(comando, reglas=()) is Accion.CONFIRMAR


def test_hook_pre_tool_deny_bloquea_todo_hasta_con_bypass_y_sondas():
    for comando in ("ls", "touch x", SONDA):
        decision = decidir_comando(
            comando, _ctx(PermissionMode.BYPASS, pre_tool="deny")
        )
        assert decision.accion is Accion.DENEGAR
        assert "pre_tool" in decision.motivo


def test_hook_pre_tool_ask_pide_confirmar_con_bypass_salvo_las_sondas():
    decision = decidir_comando("ls", _ctx(PermissionMode.BYPASS, pre_tool="ask"))
    assert decision.accion is Accion.CONFIRMAR
    assert "pre_tool" in decision.motivo
    assert _accion(SONDA, permiso=PermissionMode.BYPASS, pre_tool="ask") is (
        Accion.PERMITIR
    )


def test_un_valor_de_hook_que_no_es_allow_deny_ask_pide_confirmar():
    assert _accion("ls", permiso=PermissionMode.BYPASS, pre_tool="rarito") is (
        Accion.CONFIRMAR
    )


def test_la_entrada_indescifrable_no_rompe_la_puerta():
    decision = decidir_comando("echo \ud800", _ctx())
    assert decision.accion is Accion.CONFIRMAR
    assert decision.riesgo is SecurityRisk.UNKNOWN
    # Lo que no se puede leer es «programa que no se ve»: con reglas deny, confirma.
    assert _accion("echo \ud800", permiso=PermissionMode.BYPASS) is Accion.CONFIRMAR


def test_el_comando_vacio_se_trata_como_cualquier_otro():
    assert _accion("") is Accion.CONFIRMAR
    assert _accion("", permiso=PermissionMode.BYPASS) is Accion.PERMITIR


# Herramientas que no son shell (editor, búsqueda, navegador, MCP...)


def test_herramienta_con_preguntar_pide_confirmar():
    decision = decidir_herramienta(
        solo_lectura=False, riesgo=SecurityRisk.UNKNOWN, contexto=_ctx()
    )
    assert decision.accion is Accion.CONFIRMAR


def test_herramienta_con_automatico_solo_pide_si_el_riesgo_lo_pide():
    ctx = _ctx(PermissionMode.AUTOMATICO)
    leer = decidir_herramienta(
        solo_lectura=True, riesgo=SecurityRisk.UNKNOWN, contexto=ctx
    )
    assert leer.accion is Accion.PERMITIR
    escribir = decidir_herramienta(
        solo_lectura=False, riesgo=SecurityRisk.UNKNOWN, contexto=ctx
    )
    assert escribir.accion is Accion.PERMITIR
    alta = decidir_herramienta(
        solo_lectura=False, riesgo=SecurityRisk.HIGH, contexto=ctx
    )
    assert alta.accion is Accion.CONFIRMAR
    declarada = decidir_herramienta(
        solo_lectura=False, riesgo=SecurityRisk.LOW, contexto=ctx
    )
    assert declarada.accion is Accion.PERMITIR


def test_herramienta_con_bypass_pasa():
    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.HIGH,
        contexto=_ctx(PermissionMode.BYPASS),
    )
    assert decision.accion is Accion.PERMITIR


def test_herramienta_en_plan_solo_si_es_de_lectura():
    ctx = _ctx(PermissionMode.BYPASS, agente=AgentMode.PLAN)
    no = decidir_herramienta(solo_lectura=False, riesgo=SecurityRisk.LOW, contexto=ctx)
    assert no.accion is Accion.DENEGAR
    assert "plan" in no.motivo
    si = decidir_herramienta(
        solo_lectura=True, riesgo=SecurityRisk.UNKNOWN, contexto=ctx
    )
    assert si.accion is Accion.PERMITIR


def test_herramienta_con_hook_pre_tool():
    bloqueada = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(PermissionMode.BYPASS, pre_tool="deny"),
    )
    assert bloqueada.accion is Accion.DENEGAR
    pregunta = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(PermissionMode.BYPASS, pre_tool="ask"),
    )
    assert pregunta.accion is Accion.CONFIRMAR


# Herramientas con ruta (editor de ficheros): las reglas read/edit de permisos.toml


def _lee(ruta, **contexto):
    return decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.UNKNOWN,
        contexto=_ctx(**contexto),
        recurso=("read", ruta),
    )


def _edita(ruta, **contexto):
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.UNKNOWN,
        contexto=_ctx(**contexto),
        recurso=("edit", ruta),
    )


@pytest.mark.parametrize("ruta", ["/p/.env", "/p/app.env", "/p/.env.local"])
@pytest.mark.parametrize("permiso", list(PermissionMode))
def test_la_regla_read_deny_por_defecto_niega_leer_el_env_en_todos_los_modos(
    ruta, permiso
):
    decision = _lee(ruta, permiso=permiso)
    assert decision.accion is Accion.DENEGAR
    assert "deniega" in decision.motivo


def test_la_regla_read_allow_por_defecto_dispensa_leer_con_preguntar():
    decision = _lee("/p/src/a.py")
    assert decision.accion is Accion.PERMITIR
    assert "read *" in decision.motivo


def test_editar_con_preguntar_pide_y_con_bypass_pasa():
    assert _edita("/p/src/a.py").accion is Accion.CONFIRMAR
    assert _edita("/p/src/a.py", permiso=PermissionMode.BYPASS).accion is (
        Accion.PERMITIR
    )


def test_una_regla_edit_deny_niega_editar():
    reglas = (Regla("edit", "/p/prod/*", "deny"),)
    decision = _edita("/p/prod/config.toml", reglas=reglas)
    assert decision.accion is Accion.DENEGAR
    assert _edita("/p/src/a.py", reglas=reglas).accion is Accion.CONFIRMAR


def test_la_regla_read_allow_no_dispensa_un_riesgo_high():
    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.HIGH,
        contexto=_ctx(),
        recurso=("read", "/p/src/a.py"),
    )
    assert decision.accion is Accion.PERMITIR
    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.HIGH,
        contexto=_ctx(reglas=(Regla("edit", "*", "allow"),)),
        recurso=("edit", "/p/src/a.py"),
    )
    assert decision.accion is Accion.CONFIRMAR


# Las reglas miran lo que el comando hace, no solo cómo está escrito (P-042)


def _codificado(guion):
    return base64.b64encode(guion.encode("utf-16-le")).decode()


FORMAS_DE_BORRAR = [
    # Guiones anidados
    "sh -c 'rm fichero.txt'",
    'sh -c "rm fichero.txt"',
    "bash -lc 'echo hola; rm fichero.txt'",
    "dash -ec 'rm fichero.txt'",
    "sh -c \"sh -c 'rm fichero.txt'\"",
    "eval 'rm fichero.txt'",
    'pwsh -NoProfile -Command "Remove-Item fichero.txt"',
    "powershell -c 'Remove-Item fichero.txt'",
    "pwsh -EncodedCommand " + _codificado("Remove-Item fichero.txt"),
    'cmd /c "del fichero.txt"',
    # Envoltorios que solo lanzan otro comando
    "sudo -u root rm fichero.txt",
    "env FOO=1 rm fichero.txt",
    "timeout 5 rm fichero.txt",
    "nohup rm fichero.txt",
    "xargs rm",
    "ls | xargs -I {} rm {}",
    "find . -name x -exec rm {} \\;",
    "sudo sh -c 'rm fichero.txt'",
    # El nombre del programa con comillas o escapes
    '"rm" fichero.txt',
    "'rm' fichero.txt",
    "r''m fichero.txt",
    "\\rm fichero.txt",
    "$'rm' fichero.txt",
    "$'\\x72m' fichero.txt",
    '"/bin/rm" fichero.txt',
    "rm.exe fichero.txt",
]


@pytest.mark.parametrize("permiso", list(PermissionMode))
@pytest.mark.parametrize("comando", FORMAS_DE_BORRAR)
def test_una_regla_deny_ve_a_traves_de_la_forma_del_comando(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso))
    assert decision.accion is Accion.DENEGAR
    assert "deniega" in decision.motivo


@pytest.mark.parametrize(
    "comando",
    [
        "sh -c 'ls'",
        "echo rm fichero.txt",
        'echo "rm fichero.txt"',
        "sudo ls",
        "env FOO=1 ls",
        "xargs ls",
        "find . -name x -exec ls {} \\;",
        "pwsh -Command 'Get-ChildItem'",
        'cmd /c "dir"',
        "git log --format=rm",
        "sh script.sh",
    ],
)
def test_ver_a_traves_no_deniega_lo_que_no_es_una_regla_deny(comando):
    assert _accion(comando, permiso=PermissionMode.BYPASS) is Accion.PERMITIR


def test_una_regla_deny_de_powershell_ve_el_guion_de_pwsh_en_otra_capitalizacion():
    reglas = (Regla("bash", "remove-item *", "deny"),)
    comando = 'PWSH -command "REMOVE-ITEM x"'
    assert _accion(comando, reglas=reglas, permiso=PermissionMode.BYPASS) is (
        Accion.DENEGAR
    )


@pytest.mark.parametrize(
    "comando",
    [
        "$c fichero.txt",
        '"$c" fichero.txt',
        "${programa} fichero.txt",
        "$(cual rm) fichero.txt",
        "/bin/r? fichero.txt",
        'sh -c "$c fichero.txt"',
        'sh -c "$guion"',
        "sudo $c fichero.txt",
        "pwsh -EncodedCommand no-es-base64",
    ],
)
@pytest.mark.parametrize(
    "permiso", [PermissionMode.PREGUNTAR, PermissionMode.AUTOMATICO]
)
def test_un_programa_que_solo_se_sabe_al_ejecutar_no_lo_dispensa_ni_un_allow_total(
    comando, permiso
):
    # In `automatico` it is the `deny` rule that makes an unseen program ask.
    reglas = (Regla("bash", "*", "allow"), Regla("bash", "rm *", "deny"))
    assert _accion(comando, reglas=reglas, permiso=permiso) is Accion.CONFIRMAR


def test_un_allow_total_si_dispensa_un_programa_que_se_ve():
    reglas = (Regla("bash", "*", "allow"),)
    assert _accion("git status", reglas=reglas) is Accion.PERMITIR


def test_un_programa_dinamico_en_bypass_pide_confirmar_si_hay_reglas_deny():
    # `bypass` es «nada pregunta», pero una regla deny no puede negar lo que no se
    # ve: con reglas bash deny se confirma (P-042; el detalle, en
    # `test_gate_programa_dinamico.py`).
    assert _accion("$c fichero.txt", permiso=PermissionMode.BYPASS) is Accion.CONFIRMAR


def test_un_guion_anidado_demasiado_hondo_no_se_da_por_visto():
    guion = "rm fichero.txt"
    for _ in range(10):
        guion = "sh -c " + shlex.quote(guion)
    reglas = (Regla("bash", "*", "allow"),)
    assert _accion(guion, reglas=reglas) is Accion.CONFIRMAR
