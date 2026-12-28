"""MCP tools are named in `permisos.toml` (P-042).

Until here an MCP tool had no rule by name: the gate only saw it as an unknown
tool, so its decision depended entirely on the mode. With the identity
`mcp:<server>:<tool>` the owner decided on (2026-11-07), a rule of
`permisos.toml` can name it, and that is tested here in every mode, that it does
not match another tool, and that what the gate shows —the reason the agent reads
and the confirmation JSON— is that same name.

The doubles are the ones this kind of test uses: the real agent with the vendor
is tested in `test_vendor_conversation.py`. What changes from one place to the
next is how the listed MCP tool is called, and both real cases are covered here
(one server, with no prefix; several, with the server prefix).
"""

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.risk.mcp import nombre_mcp
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server import user_commands
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    decidir_accion,
    identidad_mcp_de_accion,
    pasar_por_la_puerta,
)

MODOS = ("preguntar", "automatico", "bypass")


class _Accion:
    def __init__(self, tool_name, id="a1", security_risk="UNKNOWN", **campos):
        self.tool_name = tool_name
        self.id = id
        self.security_risk = security_risk
        self.action = type("Accion", (), campos)()


class _HerramientaMCP:
    """A tool the vendor created out of an MCP server.

    `mcp_tool` is the definition the server returned (what tells an MCP tool
    apart from a built-in one) and the name is the one the client lists: with a
    single server, the tool's own; with several, `<server>_<tool>`.
    """

    def __init__(self, listado, servidores, solo_lectura=False):
        self.mcp_tool = type("Tool", (), {"name": listado})()
        self.annotations = type("Anotaciones", (), {"readOnlyHint": solo_lectura})()
        transporte = type(
            "Transporte",
            (),
            {"config": type("Config", (), {"mcpServers": dict.fromkeys(servidores)})()},
        )()
        self.executor = type(
            "Ejecutor", (), {"client": type("Cliente", (), {"transport": transporte})()}
        )()


def _una(servidores=("uno",), listado="alpha", solo_lectura=False):
    """An agent with ONE MCP tool and the action that calls it."""
    herramientas = {
        listado: _HerramientaMCP(listado, servidores, solo_lectura=solo_lectura)
    }
    accion = _Accion(listado, data={"ciudad": "Madrid"})
    return herramientas, accion


def _dos(herramienta="alpha", servidores=("uno", "dos")):
    """The case of several servers, where the listed name carries the prefix."""
    return _una(servidores=servidores, listado=f"uno_{herramienta}")


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


# The identity: what name each MCP tool has


def test_la_identidad_de_una_herramienta_de_un_servidor():
    herramientas, accion = _una()
    assert identidad_mcp_de_accion(herramientas, accion) == nombre_mcp("uno", "alpha")
    assert identidad_mcp_de_accion(herramientas, accion) == "mcp:uno:alpha"


def test_la_identidad_con_varios_servidores_quita_el_prefijo():
    herramientas, accion = _dos()
    assert identidad_mcp_de_accion(herramientas, accion) == "mcp:uno:alpha"


def test_la_identidad_dice_de_que_servidor_es_cada_herramienta():
    herramientas = {
        "uno_alpha": _HerramientaMCP("uno_alpha", ("uno", "dos")),
        "dos_beta": _HerramientaMCP("dos_beta", ("uno", "dos")),
    }
    assert identidad_mcp_de_accion(herramientas, _Accion("uno_alpha")) == (
        "mcp:uno:alpha"
    )
    assert identidad_mcp_de_accion(herramientas, _Accion("dos_beta")) == "mcp:dos:beta"


def test_una_herramienta_integrada_no_tiene_identidad_mcp():
    integrada = {"terminal": type("H", (), {"annotations": None})()}
    assert identidad_mcp_de_accion(integrada, _Accion("terminal")) is None


def test_sin_saber_el_servidor_no_hay_identidad():
    # A client whose transport does not name the servers: the name cannot be
    # built, and the action is decided as before, without a rule by name.
    huerfana = type("H", (), {"mcp_tool": type("T", (), {"name": "alpha"})()})()
    identidad = identidad_mcp_de_accion({"alpha": huerfana}, _Accion("alpha"))
    assert identidad is None


def test_un_servidor_cuyo_nombre_rompe_el_formato_no_construye_nada_roto():
    # `a:b` would make the name ambiguous: nothing is built, and the gate holds.
    herramientas = {"alpha": _HerramientaMCP("alpha", ("a:b",))}
    assert identidad_mcp_de_accion(herramientas, _Accion("alpha")) is None
    decision = decidir_accion(herramientas, _Accion("alpha"), _contexto())
    assert decision.accion is Accion.CONFIRMAR


# The gate respects the rule, in every mode


@pytest.fixture(autouse=True)
def configured_by_the_user(monkeypatch):
    """These servers are the user's; a project's ask (test_project_commands)."""
    monkeypatch.setattr(user_commands, "server_is_the_users", lambda server: True)


@pytest.mark.parametrize("permiso", MODOS)
def test_una_regla_deny_niega_la_herramienta_mcp_en_todos_los_modos(permiso):
    herramientas, accion = _una()
    reglas = (Regla("mcp:uno:alpha", "*", "deny"),)
    decision = decidir_accion(herramientas, accion, _contexto(permiso, reglas=reglas))
    assert decision.accion is Accion.DENEGAR
    assert "mcp:uno:alpha" in decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
def test_una_regla_allow_dispensa_la_confirmacion_en_todos_los_modos(permiso):
    herramientas, accion = _una()
    reglas = (Regla("mcp:uno:alpha", "*", "allow"),)
    decision = decidir_accion(herramientas, accion, _contexto(permiso, reglas=reglas))
    assert decision.accion is Accion.PERMITIR


@pytest.mark.parametrize("permiso", ["preguntar"])
def test_el_motivo_de_lo_permitido_nombra_la_regla_que_lo_permitio(permiso):
    # `bypass` asks for nothing, so there the mode is the reason; where the rule
    # is what dispenses, what is shown says which one.
    herramientas, accion = _una()
    reglas = (Regla("mcp:uno:alpha", "*", "allow"),)
    decision = decidir_accion(herramientas, accion, _contexto(permiso, reglas=reglas))
    assert "mcp:uno:alpha" in decision.motivo


def test_el_riesgo_declarado_bajo_deja_pasar_en_automatico():
    herramientas = {"alpha": _HerramientaMCP("alpha", ("uno",))}
    accion = _Accion("alpha", security_risk="LOW", data={})
    assert decidir_accion(herramientas, accion, _contexto("automatico")).accion is (
        Accion.PERMITIR
    )


@pytest.mark.parametrize("permiso", MODOS)
def test_sin_regla_la_herramienta_mcp_sigue_como_siempre(permiso):
    # The risk of an action nobody evaluated is UNKNOWN: only `preguntar` asks.
    herramientas, accion = _una()
    esperado = Accion.CONFIRMAR if permiso == "preguntar" else Accion.PERMITIR
    assert decidir_accion(herramientas, accion, _contexto(permiso)).accion is esperado


def test_el_patron_mira_los_argumentos_como_el_de_bash_mira_el_comando():
    herramientas, _ = _una()
    reglas = (Regla("mcp:uno:alpha", '*"/etc/*', "deny"),)
    secreto = _Accion("alpha", data={"ruta": "/etc/passwd"})
    publico = _Accion("alpha", data={"ruta": "src/"})
    assert decidir_accion(herramientas, secreto, _contexto(reglas=reglas)).accion is (
        Accion.DENEGAR
    )
    assert decidir_accion(herramientas, publico, _contexto(reglas=reglas)).accion is (
        Accion.CONFIRMAR
    )


def test_con_varios_servidores_la_regla_tambien_casa():
    herramientas, accion = _dos()
    reglas = (Regla("mcp:uno:alpha", "*", "deny"),)
    assert decidir_accion(herramientas, accion, _contexto(reglas=reglas)).accion is (
        Accion.DENEGAR
    )


# The identity does not match another tool


def test_la_regla_de_una_herramienta_no_alcanza_a_la_de_al_lado():
    herramientas, accion = _una(listado="beta")
    reglas = (Regla("mcp:uno:alpha", "*", "deny"),)
    assert decidir_accion(herramientas, accion, _contexto(reglas=reglas)).accion is (
        Accion.CONFIRMAR
    )


def test_la_regla_de_un_servidor_no_alcanza_al_otro():
    herramientas = {
        "uno_alpha": _HerramientaMCP("uno_alpha", ("uno", "dos")),
        "dos_alpha": _HerramientaMCP("dos_alpha", ("uno", "dos")),
    }
    reglas = (Regla("mcp:uno:alpha", "*", "deny"),)
    negada = decidir_accion(
        herramientas, _Accion("uno_alpha"), _contexto(reglas=reglas)
    )
    indemne = decidir_accion(
        herramientas, _Accion("dos_alpha"), _contexto(reglas=reglas)
    )
    assert negada.accion is Accion.DENEGAR
    assert indemne.accion is Accion.CONFIRMAR


def test_una_regla_de_otra_herramienta_no_nombra_a_la_de_mcp():
    reglas = (Regla("bash", "rm *", "deny"), Regla("read", "*", "allow"))
    herramientas, accion = _una()
    assert decidir_accion(herramientas, accion, _contexto(reglas=reglas)).accion is (
        Accion.CONFIRMAR
    )


# The identity is the same name in the gate and in what is shown


def test_lo_que_la_puerta_muestra_es_el_mismo_nombre():
    herramientas, accion = _una()
    reglas = (Regla("mcp:uno:alpha", "*", "deny"),)
    decision = decidir_accion(herramientas, accion, _contexto(reglas=reglas))
    # The reason is what the agent reads when the action is blocked and what
    # travels in the confirmation JSON: the name the rule decides with.
    assert nombre_mcp("uno", "alpha") in decision.motivo
    assert '"ciudad": "Madrid"' in decision.motivo


# The hook, the plan mode and the protected paths still command


@pytest.mark.parametrize("pre_tool", ["deny", "ask"])
def test_el_hook_pre_tool_alcanza_tambien_a_las_herramientas_mcp(pre_tool):
    herramientas, accion = _una()
    reglas = (Regla("mcp:uno:alpha", "*", "allow"),)
    decision = decidir_accion(
        herramientas, accion, _contexto("bypass", reglas=reglas, pre_tool=pre_tool)
    )
    assert decision.accion is (
        Accion.DENEGAR if pre_tool == "deny" else Accion.CONFIRMAR
    )


def test_en_plan_una_herramienta_mcp_de_solo_lectura_puede_pasar():
    herramientas, accion = _una(solo_lectura=True)
    assert decidir_accion(
        herramientas, accion, _contexto("bypass", agente="plan")
    ).accion is (Accion.PERMITIR)


@pytest.mark.parametrize("permiso", MODOS)
def test_en_plan_una_herramienta_mcp_no_se_niega_por_serlo(permiso):
    # The plan mode proposes and does not execute: that is what it already did
    # with any tool that does not declare itself read-only.
    herramientas, accion = _una()
    decision = decidir_accion(herramientas, accion, _contexto(permiso, agente="plan"))
    assert decision.accion is Accion.DENEGAR
    assert "modo plan" in decision.motivo


HOGAR = "/home/yo"
TOKEN = HOGAR + "/.multiagentg/.env"


@pytest.mark.parametrize("permiso", MODOS)
def test_unos_argumentos_que_nombran_el_env_del_estado_se_niegan(permiso):
    # The arguments are the input of the tool, as the path is the editor's: an
    # MCP tool naming the `.env` of the state does not pass.
    herramientas, _ = _una()
    accion = _Accion("alpha", data={"path": TOKEN})
    contexto = _contexto(
        permiso,
        reglas=(Regla("mcp:uno:alpha", "*", "allow"),),
        rutas_protegidas=(TOKEN,),
        variables=(("HOME", HOGAR),),
    )
    decision = decidir_accion(herramientas, accion, contexto)
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


# A memory write that carries a credential (P-121)


def _memoria(herramienta="mem_save", contenido="el router keeps one brain"):
    """The agent calling Engram's write tool, as the vendor lists it."""
    herramientas = {herramienta: _HerramientaMCP(herramienta, ("engram",))}
    return herramientas, _Accion(herramienta, data={"content": contenido})


def test_la_herramienta_de_memoria_se_nombrea_en_la_puerta():
    herramientas, accion = _memoria()
    assert identidad_mcp_de_accion(herramientas, accion) == nombre_mcp(
        "engram", "mem_save"
    )


@pytest.mark.parametrize("permiso", MODOS)
def test_una_escritura_de_memoria_con_un_secreto_se_deniega_en_cada_modo(permiso):
    # A memory never carries a credential (the owner's rule, P-121): no mode
    # and no rule of `permisos.toml` waives it, as with the protected paths.
    herramientas, accion = _memoria(contenido="guardar token=ghp_ABCDEFGHIJKLMNOP")
    decision = decidir_accion(herramientas, accion, _contexto(permiso))
    assert decision.accion is Accion.DENEGAR
    assert "memoria" in decision.motivo


def test_una_escritura_que_nombra_una_ruta_con_credenciales_tambien_se_deniega():
    herramientas, accion = _memoria(contenido=r"está en C:\Users\u\.multiagentg\.env")
    assert decidir_accion(herramientas, accion, _contexto()).accion is Accion.DENEGAR


def test_una_escritura_limpia_no_la_toca_esta_regla():
    herramientas, accion = _memoria()
    decision = decidir_accion(herramientas, accion, _contexto("bypass"))
    assert decision.accion is not Accion.DENEGAR


def test_una_lectura_de_memoria_con_las_mismas_palabras_no_se_deniega():
    # The rule is about what is written, not about what is asked.
    herramientas, accion = _memoria(
        herramienta="mem_search", contenido="token=ghp_ABCDEFGHIJKLMNOP"
    )
    decision = decidir_accion(herramientas, accion, _contexto("bypass"))
    assert decision.accion is not Accion.DENEGAR


# The batch of actions of the agent


class _Estado:
    def __init__(self, working_dir=None):
        self.bloqueadas = {}
        self.execution_status = "idle"
        self.workspace = type("Espacio", (), {"working_dir": working_dir})()

    def block_action(self, id, motivo):
        self.bloqueadas[id] = motivo


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _modo(estado, permiso, agente="build"):
    (estado / "prefs.toml").write_text(
        f'[agent]\nmode = "{agente}"\npermission = "{permiso}"\n', encoding="utf-8"
    )


def _regla_mcp(veredicto):
    return (
        '[[reglas]]\nherramienta = "mcp:uno:alpha"\npatron = "*"\n'
        f'veredicto = "{veredicto}"\n'
    )


def test_la_tanda_niega_la_herramienta_mcp_que_la_regla_niega(estado):
    _modo(estado, "bypass")
    (estado / "permisos.toml").write_text(_regla_mcp("deny"), encoding="utf-8")
    herramientas, accion = _una()
    state = _Estado()
    assert pasar_por_la_puerta(herramientas, state, [accion], "ESPERA") is False
    assert list(state.bloqueadas) == [accion.id]
    assert "mcp:uno:alpha" in state.bloqueadas[accion.id]


def test_la_tanda_pide_confirmacion_para_la_herramienta_mcp_sin_regla(estado):
    _modo(estado, "preguntar")
    herramientas, accion = _una()
    state = _Estado()
    assert pasar_por_la_puerta(herramientas, state, [accion], "ESPERA") is True
    assert state.bloqueadas == {}
    assert state.execution_status == "ESPERA"


def test_la_tanda_deja_pasar_la_herramienta_mcp_que_la_regla_permite(estado):
    _modo(estado, "preguntar")
    (estado / "permisos.toml").write_text(_regla_mcp("allow"), encoding="utf-8")
    herramientas, accion = _una()
    state = _Estado()
    assert pasar_por_la_puerta(herramientas, state, [accion], "ESPERA") is False
    assert state.bloqueadas == {}
    assert state.execution_status == "idle"


def test_a_credential_is_refused_when_engram_is_the_only_server():
    # With one server the listed name keeps the `engram_` the product puts on
    # every tool, and the identity is built with it.
    herramientas, accion = _memoria(
        "engram_mem_save", "guardar token=ghp_ABCDEFGHIJKLMNOP"
    )
    decision = decidir_accion(herramientas, accion, _contexto("bypass"))
    assert decision.accion is Accion.DENEGAR
    assert "memoria" in decision.motivo


@pytest.mark.parametrize(
    "herramienta",
    [
        "mem_update",
        "mem_session_summary",
        "mem_session_end",
        "mem_session_finalize",
        "mem_capture_passive",
        "mem_compare",
        "mem_judge",
        "mem_judge_many",
    ],
)
def test_every_engram_tool_that_stores_text_refuses_a_credential(herramienta):
    herramientas, accion = _memoria(herramienta, "token=ghp_ABCDEFGHIJKLMNOP")
    decision = decidir_accion(herramientas, accion, _contexto("bypass"))
    assert decision.accion is Accion.DENEGAR
    assert "memoria" in decision.motivo


@pytest.mark.parametrize(
    "nombre", ["mcp:engram:mem_search", "mcp:engram:engram_mem_search"]
)
@pytest.mark.parametrize("servidores", [("engram",), ("engram", "otro")])
def test_a_rule_matches_with_either_name_however_many_servers(nombre, servidores):
    herramientas = {
        "engram_mem_search": _HerramientaMCP("engram_mem_search", servidores)
    }
    accion = _Accion("engram_mem_search", data={"query": "router"})
    niega = _contexto("bypass", reglas=(Regla(nombre, "*", "deny"),))
    assert decidir_accion(herramientas, accion, niega).accion is Accion.DENEGAR
    permite = _contexto("preguntar", reglas=(Regla(nombre, "*", "allow"),))
    assert decidir_accion(herramientas, accion, permite).accion is Accion.PERMITIR


def test_the_last_rule_wins_across_both_names():
    herramientas, accion = _memoria("engram_mem_search")
    reglas = (
        Regla("mcp:engram:engram_mem_search", "*", "deny"),
        Regla("mcp:engram:mem_search", "*", "allow"),
    )
    contexto = _contexto("preguntar", reglas=reglas)
    assert decidir_accion(herramientas, accion, contexto).accion is Accion.PERMITIR
