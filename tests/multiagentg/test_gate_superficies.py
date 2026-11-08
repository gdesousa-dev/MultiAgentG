"""La puerta en las demás superficies que lanzan un comando, sin el vendor (P-040).

Los servidores MCP stdio y los hooks de comando pasan por la misma decisión que la
ruta bash. Lo que hace falta del servidor vendido real (`POST /api/mcp/test`, una
conversación con `mcp_config` o `hook_config`) se prueba de extremo a extremo en
`test_vendor_superficies.py`; aquí, con módulos de mentira que tienen solo lo que
engancha la puerta, el reparto fino.
"""

import json
import types

import pytest

from multiagentg.infrastructure.agent_server import gate_superficies
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    EjecucionNoAutorizada,
)


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _modo(estado, permiso):
    (estado / "prefs.toml").write_text(
        f'[agent]\nmode = "build"\npermission = "{permiso}"\n', encoding="utf-8"
    )


def _servidor(command="npx", args=("-y", "@x/servidor"), cwd=None, enabled=True):
    return types.SimpleNamespace(
        command=command, args=list(args), cwd=cwd, enabled=enabled
    )


def test_el_comando_de_un_servidor_stdio_es_su_linea_de_comandos():
    servidor = _servidor("npx", ["-y", "@x/servidor", "con espacio"])
    assert gate_superficies.comando_de_servidor_mcp(servidor) == (
        "npx -y @x/servidor 'con espacio'"
    )


def test_un_servidor_sin_argumentos_es_solo_el_comando():
    servidor = types.SimpleNamespace(command="uvx", args=None, enabled=True)
    assert gate_superficies.comando_de_servidor_mcp(servidor) == "uvx"


@pytest.mark.parametrize(
    "servidor",
    [
        types.SimpleNamespace(command=None, url="http://x/mcp", args=None),
        types.SimpleNamespace(command="", args=None),
        _servidor(enabled=False),
    ],
)
def test_un_servidor_remoto_o_apagado_no_lanza_nada(servidor):
    assert gate_superficies.comando_de_servidor_mcp(servidor) is None


def test_con_preguntar_un_servidor_stdio_pide_confirmar_y_no_pasa(estado):
    with pytest.raises(EjecucionNoAutorizada) as error:
        gate_superficies.autorizar_servidores_mcp({"a": _servidor("sh", ["-c", "x"])})
    assert error.value.status_code == 409
    assert error.value.detalle["error"] == "requiere_confirmacion"
    assert error.value.detalle["comando"] == "sh -c x"


def test_con_bypass_pasa_y_una_regla_deny_lo_niega_aun_asi(estado):
    _modo(estado, "bypass")
    gate_superficies.autorizar_servidores_mcp({"a": _servidor("sh", ["-c", "x"])})
    with pytest.raises(EjecucionNoAutorizada) as error:
        gate_superficies.autorizar_servidores_mcp(
            {"a": _servidor("rm", ["-f", "/tmp/x"])}
        )
    assert error.value.status_code == 403
    assert error.value.detalle["error"] == "comando_denegado"


def test_una_regla_deny_ve_el_guion_anidado_de_un_servidor(estado):
    _modo(estado, "bypass")
    with pytest.raises(EjecucionNoAutorizada) as error:
        gate_superficies.autorizar_servidores_mcp(
            {"a": _servidor("sh", ["-c", "rm -f /tmp/x"])}
        )
    assert error.value.status_code == 403


def test_basta_un_servidor_no_permitido_y_los_remotos_no_cuentan(estado):
    remoto = types.SimpleNamespace(command=None, url="http://x/mcp", args=None)
    _modo(estado, "bypass")
    gate_superficies.autorizar_servidores_mcp({"r": remoto})
    with pytest.raises(EjecucionNoAutorizada):
        gate_superficies.autorizar_servidores_mcp(
            {"r": remoto, "a": _servidor("rm", ["x"])}
        )


def test_la_aprobacion_es_de_un_solo_uso_y_vale_para_ese_cwd(estado):
    from multiagentg.infrastructure.agent_server.gate_ejecucion import CONFIRMACIONES

    servidores = {"a": _servidor("sh", ["-c", "x"], cwd="/trabajo")}
    with pytest.raises(EjecucionNoAutorizada) as error:
        gate_superficies.autorizar_servidores_mcp(servidores)
    assert CONFIRMACIONES.aprobar(error.value.detalle["confirmacion"])
    otro_cwd = {"a": _servidor("sh", ["-c", "x"], cwd="/otro")}
    with pytest.raises(EjecucionNoAutorizada):
        gate_superficies.autorizar_servidores_mcp(otro_cwd)
    gate_superficies.autorizar_servidores_mcp(servidores)
    with pytest.raises(EjecucionNoAutorizada):
        gate_superficies.autorizar_servidores_mcp(servidores)


# `POST /api/mcp/test` y la creación de herramientas MCP


def _modulo_de_prueba(visto):
    def _probe_mcp_server(request, cipher, mcp_oauth_factory=None):
        visto.append(("probe", gate_superficies._YA_AUTORIZADO.get()))
        return "respuesta"

    return types.SimpleNamespace(_probe_mcp_server=_probe_mcp_server)


def _peticion(servidor):
    return types.SimpleNamespace(name="s", resolved_server=servidor)


def test_la_prueba_de_mcp_no_llama_al_original_si_la_puerta_no_deja(estado):
    visto = []
    modulo = _modulo_de_prueba(visto)
    gate_superficies._envolver_prueba_mcp(modulo)
    with pytest.raises(EjecucionNoAutorizada) as error:
        modulo._probe_mcp_server(_peticion(_servidor("sh", ["-c", "x"])), None)
    assert error.value.status_code == 409
    assert visto == []


def test_la_prueba_de_mcp_llama_al_original_marcando_que_ya_se_autorizo(estado):
    _modo(estado, "bypass")
    visto = []
    modulo = _modulo_de_prueba(visto)
    gate_superficies._envolver_prueba_mcp(modulo)
    resultado = modulo._probe_mcp_server(_peticion(_servidor("sh", ["-c", "x"])), None)
    assert resultado == "respuesta"
    assert visto == [("probe", True)]
    assert gate_superficies._YA_AUTORIZADO.get() is False


def test_la_prueba_de_mcp_suelta_la_marca_aunque_el_original_falle(estado):
    _modo(estado, "bypass")

    def _probe_mcp_server(request, cipher):
        raise RuntimeError("fallo")

    modulo = types.SimpleNamespace(_probe_mcp_server=_probe_mcp_server)
    gate_superficies._envolver_prueba_mcp(modulo)
    with pytest.raises(RuntimeError):
        modulo._probe_mcp_server(_peticion(_servidor()), None)
    assert gate_superficies._YA_AUTORIZADO.get() is False


def test_la_prueba_de_mcp_de_un_servidor_remoto_pasa_sin_preguntar(estado):
    visto = []
    modulo = _modulo_de_prueba(visto)
    gate_superficies._envolver_prueba_mcp(modulo)
    remoto = types.SimpleNamespace(command=None, url="http://x/mcp", args=None)
    assert modulo._probe_mcp_server(_peticion(remoto), None) == "respuesta"


def test_la_creacion_de_herramientas_mcp_pasa_por_la_puerta(estado):
    llamadas = []

    def _prepare_mcp_config(mcp_config, **kwargs):
        llamadas.append(mcp_config)
        return "preparada"

    modulo = types.SimpleNamespace(_prepare_mcp_config=_prepare_mcp_config)
    gate_superficies._envolver_servidores_mcp(modulo)
    configuracion = {"a": _servidor("sh", ["-c", "x"])}
    with pytest.raises(EjecucionNoAutorizada):
        modulo._prepare_mcp_config(configuracion, mcp_oauth_factory=None)
    assert llamadas == []
    _modo(estado, "bypass")
    assert modulo._prepare_mcp_config(configuracion) == "preparada"
    assert llamadas == [configuracion]


def test_la_creacion_de_herramientas_no_repregunta_lo_que_la_peticion_ya_autorizo(
    estado,
):
    def _prepare_mcp_config(mcp_config):
        return "preparada"

    modulo = types.SimpleNamespace(_prepare_mcp_config=_prepare_mcp_config)
    gate_superficies._envolver_servidores_mcp(modulo)
    marca = gate_superficies._YA_AUTORIZADO.set(True)
    try:
        assert modulo._prepare_mcp_config({"a": _servidor("sh", ["-c", "x"])}) == (
            "preparada"
        )
    finally:
        gate_superficies._YA_AUTORIZADO.reset(marca)


def test_los_enganches_de_mcp_son_idempotentes(estado):
    modulo = types.SimpleNamespace(
        _prepare_mcp_config=lambda mcp_config: "x",
        _probe_mcp_server=lambda request, cipher: "x",
    )
    for envolver in (
        gate_superficies._envolver_servidores_mcp,
        gate_superficies._envolver_prueba_mcp,
    ):
        envolver(modulo)
    primera = (modulo._prepare_mcp_config, modulo._probe_mcp_server)
    gate_superficies._envolver_servidores_mcp(modulo)
    gate_superficies._envolver_prueba_mcp(modulo)
    assert (modulo._prepare_mcp_config, modulo._probe_mcp_server) == primera


# Hooks de comando


class _Tipo:
    COMMAND = "command"
    PROMPT = "prompt"
    AGENT = "agent"


class _Resultado:
    def __init__(self, success=True, exit_code=0, error=None):
        self.success = success
        self.exit_code = exit_code
        self.error = error


def _modulo_de_hooks():
    lanzados = []

    class HookExecutor:
        def __init__(self, working_dir):
            self.working_dir = working_dir

        def execute(self, hook, event, env=None):
            lanzados.append(hook.command or hook.type)
            return _Resultado()

    modulo = types.SimpleNamespace(
        HookExecutor=HookExecutor, HookType=_Tipo, HookResult=_Resultado
    )
    return modulo, lanzados


def _hook(command="", tipo=_Tipo.COMMAND):
    return types.SimpleNamespace(type=tipo, command=command)


def test_un_hook_de_comando_con_preguntar_no_se_lanza_y_dice_por_que(estado):
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    resultado = modulo.HookExecutor("/trabajo").execute(_hook("make lint"), None)
    assert lanzados == []
    assert resultado.success is False
    assert "no ejecutado por la puerta" in resultado.error
    assert "requiere_confirmacion" in resultado.error
    assert "/api/confirmaciones/" in resultado.error


def test_un_hook_de_comando_con_bypass_se_lanza(estado):
    _modo(estado, "bypass")
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    resultado = modulo.HookExecutor("/trabajo").execute(_hook("make lint"), None)
    assert lanzados == ["make lint"]
    assert resultado.success is True


def test_un_hook_de_comando_que_borra_no_se_lanza_ni_con_bypass(estado):
    _modo(estado, "bypass")
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    resultado = modulo.HookExecutor("/trabajo").execute(_hook("sh -c 'rm x'"), None)
    assert lanzados == []
    assert "comando_denegado" in resultado.error


def test_los_hooks_de_prompt_y_de_agente_no_son_comandos(estado):
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    ejecutor = modulo.HookExecutor("/trabajo")
    ejecutor.execute(_hook("", _Tipo.PROMPT), None)
    ejecutor.execute(_hook("", _Tipo.AGENT), None)
    assert lanzados == [_Tipo.PROMPT, _Tipo.AGENT]


def test_un_hook_de_comando_vacio_lo_decide_el_original(estado):
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    modulo.HookExecutor("/trabajo").execute(_hook(""), None)
    assert lanzados == [_Tipo.COMMAND]


def test_el_hook_se_aprueba_como_cualquier_comando_y_se_usa_una_vez(estado):
    from multiagentg.infrastructure.agent_server.gate_ejecucion import CONFIRMACIONES

    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    ejecutor = modulo.HookExecutor("/trabajo")
    pedido = ejecutor.execute(_hook("make lint"), None)
    detalle = json.loads(pedido.error.split(": ", 1)[1])
    assert CONFIRMACIONES.aprobar(detalle["confirmacion"])
    ejecutor.execute(_hook("make lint"), None)
    ejecutor.execute(_hook("make lint"), None)
    assert lanzados == ["make lint"]


def test_el_enganche_de_hooks_es_idempotente(estado):
    modulo, _ = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    primera = modulo.HookExecutor.execute
    gate_superficies._envolver_hooks(modulo)
    assert modulo.HookExecutor.execute is primera


# El hook posterior: `post_tool` se lee donde la herramienta YA corrió (P-043)

#: Los eventos con los que el servidor vendido avisa de que la herramienta ya
#: corrió. `use_enum_values` los entrega como este texto.
POST_TOOL_USE = "PostToolUse"


def _evento(tipo="PreToolUse"):
    return types.SimpleNamespace(event_type=tipo)


@pytest.mark.parametrize("modo", ["deny", "ask"])
def test_post_tool_en_deny_o_en_ask_no_pregunta_y_no_se_lanza(estado, modo):
    """Un hook posterior corre cuando la acción ya ocurrió: `ask` no pregunta,
    frena con su motivo; no se lanza el hook y no se crea ninguna confirmación."""
    from multiagentg.infrastructure.agent_server.gate_ejecucion import CONFIRMACIONES

    _modo(estado, "bypass")
    (estado / "hooks.toml").write_text(f'post_tool = "{modo}"\n', encoding="utf-8")
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    pendientes = len(CONFIRMACIONES._pendientes)
    resultado = modulo.HookExecutor("/trabajo").execute(
        _hook("make lint"), _evento(POST_TOOL_USE)
    )
    assert lanzados == []
    assert resultado.success is False
    assert "detenido por la puerta" in resultado.error
    assert "post_tool" in resultado.error
    assert "requiere_confirmacion" not in resultado.error
    assert len(CONFIRMACIONES._pendientes) == pendientes


def test_post_tool_en_allow_deja_pasar_el_hook_posterior(estado):
    _modo(estado, "bypass")
    (estado / "hooks.toml").write_text('post_tool = "allow"\n', encoding="utf-8")
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    resultado = modulo.HookExecutor("/trabajo").execute(
        _hook("make lint"), _evento(POST_TOOL_USE)
    )
    assert lanzados == ["make lint"]
    assert resultado.success is True


def test_el_hook_anterior_no_lo_manda_post_tool(estado):
    """`post_tool` es del punto posterior: el anterior sigue como siempre."""
    _modo(estado, "bypass")
    (estado / "hooks.toml").write_text('post_tool = "deny"\n', encoding="utf-8")
    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    resultado = modulo.HookExecutor("/trabajo").execute(
        _hook("make lint"), _evento("PreToolUse")
    )
    assert lanzados == ["make lint"]
    assert resultado.success is True


# Comandos en línea de las skills (el texto `!` seguido del comando entre comillas
# invertidas, que se ejecuta al renderizar la skill)


def _modulo_de_skills():
    lanzados = []

    def _execute_inline_command(command, working_dir=None, timeout=10.0):
        lanzados.append((command, working_dir))
        return "salida de " + command

    modulo = types.SimpleNamespace(_execute_inline_command=_execute_inline_command)
    return modulo, lanzados


def test_un_comando_de_skill_con_preguntar_no_se_lanza_y_el_texto_lo_dice(estado):
    modulo, lanzados = _modulo_de_skills()
    gate_superficies._envolver_skills(modulo)
    texto = modulo._execute_inline_command("make lint", "/trabajo", 5.0)
    assert lanzados == []
    assert texto.startswith("[Error: comando de skill no ejecutado por la puerta: ")
    assert "requiere_confirmacion" in texto


def test_un_comando_de_skill_con_bypass_se_lanza_con_sus_argumentos(estado):
    _modo(estado, "bypass")
    modulo, lanzados = _modulo_de_skills()
    gate_superficies._envolver_skills(modulo)
    assert modulo._execute_inline_command("git status", "/trabajo", 5.0) == (
        "salida de git status"
    )
    assert modulo._execute_inline_command("ls") == "salida de ls"
    assert lanzados == [("git status", "/trabajo"), ("ls", None)]


def test_un_comando_de_skill_que_borra_no_se_lanza_ni_con_bypass(estado):
    _modo(estado, "bypass")
    modulo, lanzados = _modulo_de_skills()
    gate_superficies._envolver_skills(modulo)
    texto = modulo._execute_inline_command("rm -rf /tmp/x", "/trabajo")
    assert lanzados == []
    assert "comando_denegado" in texto


def test_el_enganche_de_skills_es_idempotente(estado):
    modulo, _ = _modulo_de_skills()
    gate_superficies._envolver_skills(modulo)
    primera = modulo._execute_inline_command
    gate_superficies._envolver_skills(modulo)
    assert modulo._execute_inline_command is primera


# La bandeja única (P-044): las tres superficies dejan su confirmación en la
# MISMA lista, cada una con el origen que le toca, para que la interfaz las vea
# todas juntas y las resuelva sin saber de qué superficie vienen.


def _bandeja():
    from multiagentg.infrastructure.agent_server.gate_ejecucion import CONFIRMACIONES

    return CONFIRMACIONES.pendientes()


def _de(origen, fragmento):
    """Las pendientes de este origen que confirman esta operación.

    El registro de confirmaciones es uno por proceso y los tests comparten el
    suyo, así que cada uno busca la suya por su marca: lo que se comprueba es
    que la operación de cada origen está en la bandeja con su id.
    """
    return [
        p for p in _bandeja() if p["origen"] == origen and fragmento in p["operacion"]
    ]


def test_un_servidor_mcp_deja_su_confirmacion_con_su_origen(estado):
    with pytest.raises(EjecucionNoAutorizada) as error:
        gate_superficies.autorizar_servidores_mcp(
            {"a": _servidor("sh", ["-c", "echo mcp-044"])}
        )
    pendientes = _de("mcp", "mcp-044")
    assert len(pendientes) == 1
    assert pendientes[0]["id"] == error.value.detalle["confirmacion"]
    assert pendientes[0]["confirmar"]["ruta"] == (
        f"/api/confirmaciones/{pendientes[0]['id']}"
    )


def test_un_hook_de_comando_deja_su_confirmacion_con_su_origen(estado):
    from multiagentg.infrastructure.agent_server.gate_ejecucion import CONFIRMACIONES

    modulo, lanzados = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    pedido = modulo.HookExecutor("/trabajo").execute(_hook("echo hook-044"), None)
    detalle = json.loads(pedido.error.split(": ", 1)[1])
    assert lanzados == []
    pendientes = _de("hook", "hook-044")
    assert len(pendientes) == 1
    assert pendientes[0]["id"] == detalle["confirmacion"]
    assert pendientes[0]["contexto"] == "/trabajo"
    # Y se resuelve desde la bandeja como cualquier otra.
    assert CONFIRMACIONES.aprobar(pendientes[0]["id"]) is True
    assert _de("hook", "hook-044") == []


def test_un_comando_de_skill_deja_su_confirmacion_con_su_origen(estado):
    modulo, _ = _modulo_de_skills()
    gate_superficies._envolver_skills(modulo)
    texto = modulo._execute_inline_command("echo skill-044")
    assert "no ejecutado por la puerta" in texto
    pendientes = _de("skill", "skill-044")
    assert len(pendientes) == 1
    assert pendientes[0]["denegar"]["ruta"] == (
        f"/api/confirmaciones/{pendientes[0]['id']}/denegar"
    )


def test_las_tres_superficies_comparten_una_sola_bandeja(estado):
    with pytest.raises(EjecucionNoAutorizada):
        gate_superficies.autorizar_servidores_mcp(
            {"a": _servidor("sh", ["-c", "echo tres-044"])}
        )
    modulo, _ = _modulo_de_hooks()
    gate_superficies._envolver_hooks(modulo)
    modulo.HookExecutor("/trabajo").execute(_hook("echo tres-044"), None)
    modulo_skills, _ = _modulo_de_skills()
    gate_superficies._envolver_skills(modulo_skills)
    modulo_skills._execute_inline_command("echo tres-044")
    compartidas = [p for p in _bandeja() if "tres-044" in p["operacion"]]
    # Cada superficie deja la suya: ninguna tapa a la otra.
    assert sorted(p["origen"] for p in compartidas) == ["hook", "mcp", "skill"]
    assert len({p["id"] for p in compartidas}) == 3
