"""Declared agents: the manifest, the gate that reads it, and the model (P-125).

`agents.toml` declares, per agent, the brain profile whose model it runs with,
its agent mode, its permission mode, its tools and its permission rules. All
of those are axes that already existed: the modes are `domain.risk.modes`, the
rules are the same `Regla` of `permisos.toml` and the model comes from the
brain registry (`brains.toml`, `BrainProfile`), never stored in the agent.

What is proved here, with a FAKE brain (a profile whose `base_url` points at a
port with nothing listening: these tests never make a call, they only read the
registry):

- a declared agent runs with ITS mode, ITS permission mode and ITS rules, and
  does NOT inherit the global ones of `permisos.toml`;
- an agent that is not declared runs with nothing: the gate denies every
  command, tool and keystroke with its reason, and a headless run refuses
  before mounting anything;
- a malformed manifest, an unknown field or a brain/model that does not resolve
  is refused with its reason;
- the model the agent runs with is the one its definition names, read from the
  registry at run time.
"""

from dataclasses import replace

import pytest

from multiagentg.application.command_gate import (
    Accion,
    decidir_comando,
    decidir_entrada,
    decidir_herramienta,
)
from multiagentg.domain.agent_def import AgentDefinitionError, definicion
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server import (
    agent_server,
    gate_ejecucion,
    headless,
    mag_api,
    request_overlay,
)
from multiagentg.infrastructure.agent_server.headless import (
    TOOLS,
    HeadlessNotReady,
    _herramientas_de_la_corrida,
    _llm_de_la_corrida,
    _permission_for_run,
    _permission_of_run,
    run,
)
from multiagentg.infrastructure.brain_profiles.litellm_transport import NO_KEY_SENTINEL
from multiagentg.infrastructure.brain_profiles.profiles import load_brain_profiles

#: FAKE brain: `base_url` points at a port with nothing behind it. These tests
#: only read the registry; no LLM call is ever made.
CEREBRO_FALSO = """\
default_profile = "falso"

[[profiles]]
name = "falso"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "modelo-falso"
api_key_env = ""

[[profiles]]
name = "varios"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "modelo-falso"
api_key_env = ""
[[profiles.models]]
id = "modelo-dos"
enabled = true
status = "active"
[[profiles.models]]
id = "modelo-apagado"
enabled = false
status = "active"
"""

#: A declared agent in `plan` mode, asking permission, with one rule of its own.
REVISOR = {
    "name": "revisor",
    "brain": "varios",
    "model": "modelo-dos",
    "mode": "plan",
    "permission": "preguntar",
    "tools": ["terminal", "file_editor"],
    "reglas": [{"herramienta": "bash", "patron": "rm *", "veredicto": "deny"}],
}

#: The same agent in `build` mode with `bypass` and no rules of its own.
CORTITO = {
    "name": "cortito",
    "brain": "falso",
    "mode": "build",
    "permission": "bypass",
}


@pytest.fixture
def estado(tmp_path, monkeypatch):
    """A state directory of its own, with the fake brain and nothing else."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(CEREBRO_FALSO, encoding="utf-8")
    return tmp_path


def _declarado(estado, agente):
    return mag_api.leer_agentes(estado)[agente]


# --- The manifest, as pure data -----------------------------------------------


def test_una_declaracion_valida_se_lee():
    defn = definicion(dict(REVISOR))
    assert defn.name == "revisor"
    assert defn.brain == "varios"
    assert defn.model == "modelo-dos"
    assert defn.execution is AgentMode.PLAN
    assert defn.permission is PermissionMode.PREGUNTAR
    assert defn.tools == ("terminal", "file_editor")
    assert defn.reglas[0].herramienta == "bash"
    assert defn.reglas[0].patron == "rm *"
    assert defn.reglas[0].veredicto == "deny"


def test_una_declaracion_sin_herramientas_ni_reglas_es_valida():
    defn = definicion(dict(CORTITO))
    assert defn.tools == ()
    assert defn.reglas == ()
    assert defn.model is None


def test_un_campo_desconocido_se_rechaza_con_su_motivo():
    with pytest.raises(AgentDefinitionError, match="campo desconocido"):
        definicion({**CORTITO, "modelo": "modelo-falso"})


def test_un_modo_desconocido_se_rechaza_con_su_motivo():
    with pytest.raises(AgentDefinitionError, match="mode"):
        definicion({**CORTITO, "mode": "volar"})


def test_un_permiso_desconocido_se_rechaza_con_su_motivo():
    with pytest.raises(AgentDefinitionError, match="permission"):
        definicion({**CORTITO, "permission": "sudo"})


def test_un_veredicto_desconocido_en_una_regla_se_rechaza():
    con_regla = {
        **CORTITO,
        "reglas": [{"herramienta": "bash", "patron": "rm *", "veredicto": "quizá"}],
    }
    with pytest.raises(AgentDefinitionError, match="veredicto no válido"):
        definicion(con_regla)


def test_un_nombre_invalido_se_rechaza():
    with pytest.raises(AgentDefinitionError, match="name"):
        definicion({**CORTITO, "name": "Revisor"})


def test_una_declaracion_sin_cerebro_se_rechaza():
    sin_cerebro = {k: v for k, v in CORTITO.items() if k != "brain"}
    with pytest.raises(AgentDefinitionError, match="brain"):
        definicion(sin_cerebro)


def test_herramientas_que_no_son_lista_se_rechazan():
    with pytest.raises(AgentDefinitionError, match="tools"):
        definicion({**CORTITO, "tools": "terminal"})


def test_reglas_que_no_son_lista_se_rechazan():
    with pytest.raises(AgentDefinitionError, match="reglas"):
        definicion({**CORTITO, "reglas": "rm * deny"})


def test_una_declaracion_que_no_es_tabla_se_rechaza():
    with pytest.raises(AgentDefinitionError, match="tabla"):
        definicion(["revisor"])


# --- The manifest on disk (mag_api, reusing prefs/permisos machinery) ---------


def test_el_manifiesto_se_escribe_y_se_vuelve_a_leer(estado):
    escritos = mag_api.guardar_agentes([REVISOR, CORTITO], estado)
    assert [fila["name"] for fila in escritos] == ["revisor", "cortito"]
    leidos = mag_api.leer_agentes(estado)
    assert leidos["revisor"].execution is AgentMode.PLAN
    assert leidos["revisor"].reglas[0].veredicto == "deny"
    assert leidos["cortito"].permission is PermissionMode.BYPASS


def test_dos_agentes_con_el_mismo_nombre_se_rechazan(estado):
    with pytest.raises(mag_api.MagApiError, match="repetiría un nombre"):
        mag_api.guardar_agentes([CORTITO, dict(CORTITO)], estado)


def test_una_clave_desconocida_en_el_manifiesto_se_rechaza(estado):
    (estado / "agents.toml").write_text("agentes_extra = 1\n", encoding="utf-8")
    with pytest.raises(mag_api.MagApiError, match="clave desconocida"):
        mag_api.leer_agentes(estado)


def test_un_manifiesto_corrupto_se_rechaza_con_su_motivo(estado):
    (estado / "agents.toml").write_text("[[[roto\n", encoding="utf-8")
    with pytest.raises(mag_api.MagApiError, match="corrupto"):
        mag_api.leer_agentes(estado)


def test_un_cerebro_que_no_esta_en_brains_se_rechaza(estado):
    with pytest.raises(mag_api.MagApiError, match=r"no está declarado en brains\.toml"):
        mag_api.guardar_agentes([{**CORTITO, "brain": "fantasma"}], estado)


def test_un_modelo_que_no_es_activo_de_su_cerebro_se_rechaza(estado):
    apagado = {**REVISOR, "model": "modelo-apagado"}
    with pytest.raises(mag_api.MagApiError, match="no es un modelo activo"):
        mag_api.guardar_agentes([apagado], estado)


def test_el_nombre_del_agente_se_valida_en_prefs(estado):
    mag_api.guardar_prefs({"agent": {"definition": "revisor"}})
    assert mag_api.leer_prefs()["agent"]["definition"] == "revisor"
    with pytest.raises(mag_api.MagApiError, match=r"agent\.definition"):
        mag_api.guardar_prefs({"agent": {"definition": "Revisor"}})


def test_la_definicion_no_se_anuncia_en_el_valor_por_defecto(estado):
    """The default is a contract another revision compares (P-118): the key is
    valid once set, and it is not invented where nothing was ever set."""
    assert "definition" not in mag_api.leer_prefs()["agent"]


# --- The gate reads the definition --------------------------------------------


def test_un_agente_declarado_manda_en_la_puerta(estado):
    mag_api.guardar_agentes([REVISOR], estado)
    # A global rule the agent must NOT inherit: its rules are its own. `ls*` is
    # LOW risk, so the only thing that could let it through is that rule.
    mag_api.guardar_permisos(
        [{"herramienta": "bash", "patron": "ls *", "veredicto": "allow"}]
    )
    mag_api.guardar_prefs({"agent": {"definition": "revisor"}})

    contexto = gate_ejecucion.leer_contexto()
    assert contexto.agente is AgentMode.PLAN
    assert contexto.permiso is PermissionMode.PREGUNTAR
    # Its rules are its own: the declared one and NOT the global one.
    assert [r.patron for r in contexto.reglas] == ["rm *"]
    assert contexto.agente_no_declarado is None

    # Its own mode: `plan` proposes, it does not execute.
    decision = decidir_comando("touch fichero.txt", contexto)
    assert decision.accion is Accion.DENEGAR
    # Without inheriting the global `bash ls * allow`, the same command asks.
    assert decidir_comando("ls /tmp", contexto).accion is Accion.CONFIRMAR
    # Its own `rm * deny` holds in its own mode, too.
    assert decidir_comando("rm -rf /tmp/x", contexto).accion is Accion.DENEGAR


def test_un_agente_sin_reglas_no_hereda_ni_las_globales_ni_las_por_defecto(estado):
    mag_api.guardar_agentes([CORTITO], estado)
    # A global rule AND the product defaults both say `rm *`: an agent that
    # declares no rules gets neither.
    mag_api.guardar_permisos(
        [{"herramienta": "bash", "patron": "rm *", "veredicto": "deny"}]
    )
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})

    contexto = gate_ejecucion.leer_contexto()
    assert contexto.reglas == ()
    assert decidir_comando("rm -rf /tmp/x", contexto).accion is Accion.PERMITIR


def test_la_regla_propia_de_un_agente_bypass_lo_frena(estado):
    con_regla = {
        **CORTITO,
        "reglas": [{"herramienta": "bash", "patron": "rm *", "veredicto": "deny"}],
    }
    mag_api.guardar_agentes([con_regla], estado)
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})

    contexto = gate_ejecucion.leer_contexto()
    assert contexto.permiso is PermissionMode.BYPASS
    # Its own `rm * deny` holds, as it does in `permisos.toml`.
    decision = decidir_comando("rm -rf /tmp/x", contexto)
    assert decision.accion is Accion.DENEGAR
    assert "rm *" in decision.motivo
    # With no rules of its own, `bypass` still decides by its mode.
    assert decidir_comando("git status", contexto).accion is Accion.PERMITIR


def test_un_agente_no_declarado_no_corre_con_nada(estado):
    mag_api.guardar_prefs({"agent": {"definition": "fantasma"}})

    contexto = gate_ejecucion.leer_contexto()
    assert contexto.agente_no_declarado == "fantasma"

    decision = decidir_comando("ls", contexto)
    assert decision.accion is Accion.DENEGAR
    assert "no está declarado" in decision.motivo
    # Not even a read-only tool, not even a keystroke to a running process.
    herramienta = decidir_herramienta(
        solo_lectura=True, riesgo=SecurityRisk.LOW, contexto=contexto
    )
    assert herramienta.accion is Accion.DENEGAR
    assert decidir_entrada(contexto).accion is Accion.DENEGAR


def test_un_manifiesto_corrupto_con_agente_activo_no_deja_correr_nada(estado):
    (estado / "agents.toml").write_text("[[[roto\n", encoding="utf-8")
    mag_api.guardar_prefs({"agent": {"definition": "revisor"}})

    contexto = gate_ejecucion.leer_contexto()
    assert contexto.agente_no_declarado == "revisor"
    assert decidir_comando("ls", contexto).accion is Accion.DENEGAR


# --- The model comes from the registry (fake brain) ---------------------------


def test_el_modelo_del_agente_sale_del_registro(estado):
    mag_api.guardar_agentes([REVISOR], estado)
    campos = mag_api.modelo_de_agente("revisor", base=estado)
    assert campos["model"] == "openai/modelo-dos"
    assert campos["base_url"] == "http://127.0.0.1:9/v1"
    assert campos["api_key"] is NO_KEY_SENTINEL


def test_un_agente_sin_modelo_corre_con_el_de_su_perfil(estado):
    mag_api.guardar_agentes([CORTITO], estado)
    campos = mag_api.modelo_de_agente("cortito", base=estado)
    assert campos["model"] == "openai/modelo-falso"


def test_un_agente_no_declarado_no_tiene_modelo(estado):
    with pytest.raises(mag_api.MagApiError, match="no está declarado"):
        mag_api.modelo_de_agente("fantasma", base=estado)


# --- The headless run of a declared agent -------------------------------------


def test_una_corrida_de_un_agente_no_declarado_no_arranca(estado, tmp_path):
    trabajo = tmp_path / "repo"
    trabajo.mkdir()
    with pytest.raises(HeadlessNotReady, match="no está declarado"):
        run("lista src/", repo=str(trabajo), state_dir=estado, agent="fantasma")


def test_la_corrida_elige_el_llm_del_agente_declarado(estado):
    mag_api.guardar_agentes([REVISOR, CORTITO], estado)
    almacen = load_brain_profiles(estado)

    con_agente = _llm_de_la_corrida(
        _declarado(estado, "revisor"), almacen.profiles["varios"], estado
    )
    assert con_agente["model"] == "openai/modelo-dos"

    sin_agente = _llm_de_la_corrida(None, almacen.profiles["varios"], estado)
    assert sin_agente["model"] == "openai/modelo-falso"


def test_la_corrida_usa_el_modelo_y_request_de_la_capa_del_proyecto(
    estado, tmp_path, monkeypatch
):
    mag_api.guardar_agentes([{**CORTITO, "brain": "varios"}], estado)
    proyecto = tmp_path / "repo"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "agents.toml").write_text(
        '[[agents]]\nname = "cortito"\nbrain = "varios"\nmodel = "modelo-dos"\n'
        '[agents.request.headers]\nX-Proyecto = "uno"\n'
        "[agents.request.body]\ntemperature = 0.4\n",
        encoding="utf-8",
    )
    recibida = {}

    def conversacion_falsa(**campos):
        recibida.update(campos)
        return "resultado"

    monkeypatch.setattr(agent_server, "VENDOR_AVAILABLE", True)
    monkeypatch.setattr(headless, "_run_conversation", conversacion_falsa)

    assert run("lista", repo=str(proyecto), state_dir=estado, agent="cortito") == (
        "resultado"
    )
    assert recibida["llm"]["model"] == "openai/modelo-dos"
    llamada = request_overlay.carried(
        {"extra_body": recibida["llm"]["litellm_extra_body"]}
    )
    assert llamada["extra_headers"] == {"X-Proyecto": "uno"}
    assert llamada["extra_body"] == {"temperature": 0.4}


def test_la_corrida_rechaza_un_agente_deshabilitado_por_el_proyecto(
    estado, tmp_path, monkeypatch
):
    mag_api.guardar_agentes([CORTITO], estado)
    proyecto = tmp_path / "repo"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "agents.toml").write_text(
        '[[agents]]\nname = "cortito"\ndisabled = true\n', encoding="utf-8"
    )
    monkeypatch.setattr(agent_server, "VENDOR_AVAILABLE", False)
    monkeypatch.setattr(agent_server, "_vendor_error", "sonda")

    with pytest.raises(HeadlessNotReady, match="deshabilitado"):
        run("lista", repo=str(proyecto), state_dir=estado, agent="cortito")


def test_las_herramientas_de_la_corrida_se_ajustan_a_la_declaracion(estado):
    mag_api.guardar_agentes([REVISOR], estado)
    declarado = _declarado(estado, "revisor")

    assert _herramientas_de_la_corrida(declarado) == ("terminal", "file_editor")
    assert _herramientas_de_la_corrida(replace(declarado, tools=())) == TOOLS
    with pytest.raises(HeadlessNotReady, match="no declara ninguna herramienta"):
        _herramientas_de_la_corrida(replace(declarado, tools=("browser",)))


def test_el_permiso_de_la_corrida_es_el_declarado_sin_sustituirlo(estado):
    mag_api.guardar_agentes([REVISOR], estado)
    declarado = _declarado(estado, "revisor")

    # No `preguntar` → `automatico` substitution: the declaration is the decision.
    assert _permission_of_run("", declarado) == ("preguntar", "preguntar")
    # An explicit request still fixes the run's mode.
    assert _permission_of_run("bypass", declarado) == ("bypass", "preguntar")


def test_la_definicion_y_el_modo_se_guardan_solo_durante_la_corrida(estado):
    """While the run lasts, `agent.definition` is the one the gate reads.

    The run writes it into `prefs.toml` —the same file `/api/modos` writes, the
    one the gate reads on every decision— and puts back the exact bytes it
    found: a one-shot run does not change the setting the canvas shows.
    """
    previo = 'agent = {mode = "build", permission = "preguntar"}\n'
    (estado / "prefs.toml").write_text(previo, encoding="utf-8")

    with _permission_for_run("automatico", "revisor"):
        guardado = mag_api.leer_prefs()["agent"]
        assert guardado["permission"] == "automatico"
        assert guardado["definition"] == "revisor"

    assert (estado / "prefs.toml").read_text(encoding="utf-8") == previo
