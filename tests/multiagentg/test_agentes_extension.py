"""The authoring detail on top of a declared agent (J-3 … J-8 of the deep parity
audit).

`test_agentes.py` proves the manifest as it was: the brain, the mode, the
permission mode, the tools and the rules, all axes that already existed. This
file proves what an author can declare ON TOP of that, with the same rule —a bad
value is an error with its reason, and nothing is a flag nobody reads—:

- `model = "modelo#variante"`: the agent runs against the variant its brain's
  model declares, and a variant nobody declares is refused naming it (J-3);
- `steps`: after N model steps the tools are withdrawn and the agent answers a
  text summary instead of looping; without it, nothing changes (J-4);
- `hidden`, `color` and `disabled`: out of the listings but usable by id, the
  colour the interface paints it with, and refused at its config level (J-5);
- `request`: headers and body fields that travel with THIS agent's calls only,
  and a credential in it never reaching the log (J-6);
- an id re-declared by a later layer merges over the one already declared
  (J-8): scalars replace, the `request` maps merge and the rules append.

J-7 (the built-in profile set) is in `test_builtin_agents.py`; `domain/agents.py`
is the installer catalog, not a profile set.

Seventeen tests, each naming the behaviour it proves.
"""

import logging

import pytest

from multiagentg.application.command_gate import (
    Accion,
    decidir_comando,
    decidir_entrada,
    decidir_herramienta,
)
from multiagentg.domain.agent_def import AgentDefinitionError, definicion
from multiagentg.domain.agent_profiles import BUILTIN_IDS
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server import (
    callers,
    gate_ejecucion,
    guardia,
    headless,
    mag_api,
    request_overlay,
)
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    leer_contexto,
    pasar_por_la_puerta,
)

#: FAKE brain: `base_url` points at a port with nothing behind it. These tests
#: only read the registry; no LLM call is ever made. `modelo-dos` declares the
#: variant `alta`, which is the one an agent can ask for with `#`.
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
[profiles.models.variants]
alta = "-pensado"
[[profiles.models]]
id = "modelo-apagado"
enabled = false
status = "active"
"""

#: A declared agent: the same one `test_agentes.py` uses.
REVISOR = {
    "name": "revisor",
    "brain": "varios",
    "model": "modelo-dos",
    "mode": "plan",
    "permission": "preguntar",
    "tools": ["terminal", "file_editor"],
    "reglas": [{"herramienta": "bash", "patron": "rm *", "veredicto": "deny"}],
}

#: The simplest declaration that is valid: no model, no tools, no rules.
CORTITO = {
    "name": "cortito",
    "brain": "falso",
    "mode": "build",
    "permission": "bypass",
}

#: A credential long enough to be remembered for redaction, as a real one is.
CREDENCIAL = "credencial-secreta-del-agente-1234"


@pytest.fixture
def estado(tmp_path, monkeypatch):
    """A state directory of its own, with the fake brain and nothing else."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(CEREBRO_FALSO, encoding="utf-8")
    return tmp_path


class _Accion:
    """An action of the agent: only what the gate reads."""

    def __init__(self, id="a1", comando="ls /tmp"):
        self.tool_name = "terminal"
        self.id = id
        self.security_risk = "LOW"
        self.action = type("A", (), {"command": comando})()


class _Herramienta:
    annotations = None


class _Estado:
    """The conversation state: only what the gate reads."""

    def __init__(self, working_dir=None):
        self.id = "conv-1"
        self.bloqueadas = {}
        self.execution_status = "idle"
        self.workspace = type("E", (), {"working_dir": str(working_dir or "")})()

    def block_action(self, id, motivo):
        self.bloqueadas[id] = motivo


HERRAMIENTAS = {"terminal": _Herramienta()}


def _definir(estado, agentes):
    filas = agentes if isinstance(agentes, list) else [agentes]
    return mag_api.guardar_agentes(filas, estado)


def _capa_de_proyecto(proyecto, texto):
    carpeta = proyecto / ".mag"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "agents.toml").write_text(texto, encoding="utf-8")
    return proyecto


# --- J-3 · the model with its variant ----------------------------------------


def test_un_agente_con_variante_corre_contra_la_variante(estado):
    _definir(estado, {**REVISOR, "model": "modelo-dos#alta"})

    campos = mag_api.modelo_de_agente("revisor", base=estado)

    # The variant resolves to what the model declares it resolves to: the base
    # id plus the declared suffix, and not the base id with the marker on it.
    assert campos["model"] == "openai/modelo-dos-pensado"


def test_una_variante_que_el_modelo_no_declara_se_rechaza_nombrandola(estado):
    with pytest.raises(mag_api.MagApiError, match="variante 'baja' no la declara"):
        _definir(estado, {**REVISOR, "model": "modelo-dos#baja"})


def test_una_variante_de_un_modelo_que_no_es_activo_se_rechaza(estado):
    with pytest.raises(mag_api.MagApiError, match="no es un modelo activo"):
        _definir(estado, {**REVISOR, "model": "modelo-apagado#alta"})


def test_la_variante_viaja_tambien_con_el_perfil_enrutado(estado):
    from multiagentg.infrastructure.agent_server.llm_agente import llm_enrutado
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    perfil = load_brain_profiles(estado).profiles["varios"]

    llm = llm_enrutado(perfil, 4321, "t" * 32, "modelo-dos#alta")

    # The routed profile names the brain and travels the resolved model, so
    # choosing a variant is not lost when the call goes through `/v1`.
    assert llm["model"] == "openai/varios/modelo-dos-pensado"


# --- J-4 · the cap of model steps --------------------------------------------


def test_el_tope_de_pasos_detiene_el_bucle_y_pide_un_resumen_en_texto(estado):
    _definir(estado, {**CORTITO, "steps": 3})
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})
    trabajo = estado / "repo"

    contexto = leer_contexto(str(trabajo))
    assert contexto.steps_maximo == 3

    # The first two model steps of the SAME conversation decide as always:
    # nothing is blocked there.
    for paso in (1, 2):
        previo = _Estado()
        previo.id = "conv-tope"
        pasar_por_la_puerta(HERRAMIENTAS, previo, [_Accion(f"a{paso}")], "E")
        assert previo.bloqueadas == {}

    # The third step reaches the cap: the tools are withdrawn, so the action is
    # blocked with the reason, and the agent answers a text summary.
    tercero = _Estado()
    tercero.id = "conv-tope"
    pasar_por_la_puerta(HERRAMIENTAS, tercero, [_Accion("a3")], "E")
    assert set(tercero.bloqueadas) == {"a3"}
    motivo = tercero.bloqueadas["a3"]
    assert "3" in motivo and "tope" in motivo
    assert "resumen" in motivo and "texto" in motivo

    # Once the cap is reached, the conversation stays closed to tools: another
    # action of a later step is refused the same way.
    cuarto = _Estado()
    cuarto.id = "conv-tope"
    pasar_por_la_puerta(HERRAMIENTAS, cuarto, [_Accion("a4")], "E")
    assert set(cuarto.bloqueadas) == {"a4"}


def _motivo_de_paso(conversacion: str, maximo: int) -> str:
    estado = _Estado()
    estado.id = conversacion
    return gate_ejecucion._contar_paso_de_la_conversacion(estado, maximo)


def test_el_recuerdo_de_pasos_esta_acotado_antes_de_alcanzar_un_tope(monkeypatch):
    monkeypatch.setattr(gate_ejecucion, "_PASOS", {})
    monkeypatch.setattr(gate_ejecucion, "_CONVERSACIONES_RECORDADAS", 2)

    assert _motivo_de_paso("a", 3) == ""
    assert _motivo_de_paso("b", 3) == ""
    assert _motivo_de_paso("c", 3) == ""

    assert len(gate_ejecucion._PASOS) == 2
    assert set(gate_ejecucion._PASOS) == {"b", "c"}


def test_el_desalojo_nunca_rehabilita_una_conversacion_ya_cerrada(monkeypatch):
    monkeypatch.setattr(gate_ejecucion, "_PASOS", {})
    monkeypatch.setattr(gate_ejecucion, "_CONVERSACIONES_RECORDADAS", 2)

    assert _motivo_de_paso("cerrada", 2) == ""
    assert "tope" in _motivo_de_paso("cerrada", 2)
    assert _motivo_de_paso("activa", 3) == ""
    assert _motivo_de_paso("otra", 3) == ""
    assert "tope" in _motivo_de_paso("otra", 1)

    assert "tope" in _motivo_de_paso("cerrada", 2)
    assert len(gate_ejecucion._PASOS) == 2
    assert "cerrada" in gate_ejecucion._PASOS


def test_un_mapa_lleno_de_conversaciones_cerradas_falla_cerrado(monkeypatch):
    monkeypatch.setattr(gate_ejecucion, "_PASOS", {})
    monkeypatch.setattr(gate_ejecucion, "_CONVERSACIONES_RECORDADAS", 2)

    assert "tope" in _motivo_de_paso("a", 1)
    assert "tope" in _motivo_de_paso("b", 1)
    assert _motivo_de_paso("nueva", 3)

    assert len(gate_ejecucion._PASOS) == 2
    assert set(gate_ejecucion._PASOS) == {"a", "b"}
    assert "tope" in _motivo_de_paso("a", 1)


def test_sin_tope_declarado_el_comportamiento_no_cambia(estado):
    _definir(estado, CORTITO)
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})

    contexto = leer_contexto()
    assert contexto.steps_maximo is None

    # Five model steps of the same conversation: nothing blocked, as before.
    hist = _Estado()
    hist.id = "conv-libre"
    for paso in range(5):
        pasar_por_la_puerta(HERRAMIENTAS, hist, [_Accion(f"a{paso}", "ls /tmp")], "E")
    assert hist.bloqueadas == {}


def test_un_tope_que_no_es_un_entero_positivo_se_rechaza():
    with pytest.raises(AgentDefinitionError, match="steps debe ser al menos 1"):
        definicion({**CORTITO, "steps": 0})
    with pytest.raises(AgentDefinitionError, match="steps debe ser un entero"):
        definicion({**CORTITO, "steps": "tres"})


# --- J-5 · hidden, color and disabled ----------------------------------------


def test_un_agente_oculto_no_se_lista_pero_se_usa_por_id(estado):
    _definir(estado, {**CORTITO, "hidden": True})
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})

    assert "cortito" not in mag_api.listar_agentes(estado)
    assert "cortito" in mag_api.leer_agentes(estado)

    # Usable by id: it has its model, and the gate resolves it by its name.
    assert mag_api.modelo_de_agente("cortito", base=estado)["model"]
    contexto = leer_contexto()
    assert contexto.agente_no_declarado is None
    assert contexto.permiso is PermissionMode.BYPASS


def test_el_color_declarado_se_guarda_y_un_color_invalido_se_rechaza(estado):
    escritos = _definir(estado, {**CORTITO, "color": "#ff6b6b"})
    assert escritos[0]["color"] == "#ff6b6b"

    leido = mag_api.leer_agentes(estado)["cortito"]
    assert leido.color == "#ff6b6b"
    # A colour hides nobody: the agent is still listed.
    assert "cortito" in mag_api.listar_agentes(estado)

    with pytest.raises(AgentDefinitionError, match="color 'rojo' no válido"):
        definicion({**CORTITO, "color": "rojo"})


def test_el_listado_del_doctor_oculta_agentes_y_muestra_su_color(estado):
    from multiagentg.presentation import cli

    _definir(
        estado,
        [
            {**CORTITO, "hidden": True},
            {**REVISOR, "color": "#ff6b6b"},
            {
                **CORTITO,
                "name": "apagado",
                "disabled": True,
            },
        ],
    )
    documento = mag_api._leer_toml(estado / "agents.toml", {})

    resumen = cli._resumen_de_fuente("agents.toml", documento, estado)

    assert resumen == "1 agents: revisor (color #ff6b6b)"
    assert "cortito" not in resumen
    assert "apagado" not in resumen


def test_un_agente_deshabilitado_se_rehaza_con_su_motivo(estado):
    _definir(estado, {**CORTITO, "disabled": True})
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})

    with pytest.raises(mag_api.MagApiError, match="está deshabilitado"):
        mag_api.modelo_de_agente("cortito", base=estado)

    # The gate refuses it with its own reason, which is not "it does not exist".
    contexto = leer_contexto()
    assert contexto.agente_deshabilitado == "cortito"
    assert contexto.agente_no_declarado is None
    decision = decidir_comando("ls", contexto)
    assert decision.accion is Accion.DENEGAR
    assert "deshabilitado" in decision.motivo
    assert (
        decidir_herramienta(
            solo_lectura=True, riesgo=SecurityRisk.LOW, contexto=contexto
        ).accion
        is Accion.DENEGAR
    )
    assert decidir_entrada(contexto).accion is Accion.DENEGAR

    # And the gate that applies every action of the agent: the action is blocked
    # in the conversation, with the same reason, before anything runs.
    corrida = _Estado()
    pasar_por_la_puerta(HERRAMIENTAS, corrida, [_Accion("a1")], "E")
    assert set(corrida.bloqueadas) == {"a1"}
    assert "deshabilitado" in corrida.bloqueadas["a1"]

    # A run does not start with it either.
    with pytest.raises(headless.HeadlessNotReady, match="deshabilitado"):
        headless._agente_declarado("cortito", estado)


# --- J-6 · the `request` overlay ----------------------------------------------


def test_la_superposicion_viaja_solo_con_las_llamadas_de_su_agente(estado):
    _definir(
        estado,
        [
            {
                **CORTITO,
                "request": {
                    "headers": {"X-Acme": "ruta-uno"},
                    "body": {"temperature": 0.2},
                },
            },
            REVISOR,
        ],
    )

    # The model says whose they are; the values are read when a call leaves.
    con = mag_api.modelo_de_agente("cortito", base=estado)
    assert "extra_headers" not in con
    assert "ruta-uno" not in str(con)
    llamada = request_overlay.carried({"extra_body": con["litellm_extra_body"]})
    assert llamada["extra_headers"] == {"X-Acme": "ruta-uno"}
    assert llamada["extra_body"] == {"temperature": 0.2}

    # Another agent's calls carry nothing of it.
    sin = mag_api.modelo_de_agente("revisor", base=estado)
    assert "extra_headers" not in sin
    assert "litellm_extra_body" not in sin


def _llamada_de(estado, **campos):
    """A call of `cortito` as it leaves, with these headers of the client's own."""
    fields = mag_api.modelo_de_agente("cortito", base=estado)
    body = {**fields["litellm_extra_body"], "suyo": 1}
    return request_overlay.carried({"extra_body": body, **campos})


def test_la_superposicion_se_suma_a_lo_que_la_llamada_ya_lleva(estado):
    headers = {"x-title": "del-agente", "X-Litellm-Session-Id": "otra", "X-A": "a"}
    _definir(estado, [{**CORTITO, "request": {"headers": headers}}])
    suyas = {"X-Title": "del-cliente", "x-litellm-session-id": "s", "X-B": "b"}
    llamada = _llamada_de(estado, extra_headers=suyas, model="m")
    # The agent's win over the client's by the same name, whatever its case, except
    # the ones that say which call this is.
    assert llamada == {
        "model": "m",
        "extra_body": {"suyo": 1},
        "extra_headers": {
            "x-title": "del-agente",
            "x-litellm-session-id": "s",
            "X-A": "a",
            "X-B": "b",
        },
    }


def test_una_llamada_a_nuestro_v1_no_lleva_la_superposicion(estado):
    _definir(estado, [{**CORTITO, "request": {"headers": {"X-A": CREDENCIAL}}}])
    # `/v1` adds it by the ticket: it does not have to travel twice.
    ticket = {callers.TICKET_HEADER: "t"}
    assert _llamada_de(estado, extra_headers=ticket)["extra_headers"] == ticket


@pytest.mark.parametrize(
    ("cambio", "motivo"),
    [
        ({"disabled": True}, "deshabilitado"),
        ({"mode": "subagent"}, "cannot run as a primary"),
        ({"brain": "varios"}, "declared for the brain 'varios'"),
    ],
)
def test_una_referencia_que_ya_no_vale_para_la_llamada(estado, cambio, motivo):
    agente = {**CORTITO, "request": {"headers": {"X-A": CREDENCIAL}}}
    _definir(estado, [agente])
    campos = mag_api.modelo_de_agente("cortito", base=estado)
    _definir(estado, [{**agente, **cambio}])
    with pytest.raises(request_overlay.OverlayRefused, match=motivo) as negada:
        request_overlay.carried({"extra_body": campos["litellm_extra_body"]})
    assert CREDENCIAL not in str(negada.value)


def test_una_credencial_de_la_superposicion_no_llega_al_log(estado):
    _definir(
        estado,
        [{**CORTITO, "request": {"headers": {"X-Credencial": CREDENCIAL}}}],
    )
    # Making the agent's LLM registers the credential for redaction: the error of a
    # provider that repeats it would otherwise write it out.
    assert CREDENCIAL not in str(mag_api.modelo_de_agente("cortito", base=estado))

    registro = logging.LogRecord(
        "uvicorn.error",
        logging.INFO,
        __file__,
        1,
        "ValidationError: model X-Credencial header=%s is not valid",
        (CREDENCIAL,),
        None,
    )
    assert guardia.RedactaClaveDeSesion().filter(registro) is True
    linea = registro.getMessage()
    assert CREDENCIAL not in linea
    assert guardia.TAPADO in linea


def test_una_cabecera_con_un_caracter_de_control_se_rechaza():
    with pytest.raises(AgentDefinitionError, match="carácter de control"):
        definicion({**CORTITO, "request": {"headers": {"X-Acme": "valor\notro"}}})


class _Nodo:
    def __init__(self, **campos):
        self.__dict__.update(campos)

    def model_copy(self, update):
        return _Nodo(**{**self.__dict__, **update})


class _ServicioDeConversacion:
    def __init__(self):
        self.recibida = None

    @staticmethod
    async def start_conversation(self, request):
        self.recibida = request
        return _Nodo(id="conv-1")

    start_acp_conversation = start_conversation


def test_el_servidor_aplica_la_superposicion_al_llm_de_la_conversacion(
    estado, monkeypatch
):
    import asyncio

    from multiagentg.infrastructure.agent_server import gate_ejecucion

    _definir(
        estado,
        {
            **CORTITO,
            "request": {
                "headers": {"X-Acme": "ruta-uno"},
                "body": {"temperature": 0.2},
            },
        },
    )
    mag_api.guardar_prefs({"agent": {"definition": "cortito"}})
    monkeypatch.setattr(
        "multiagentg.infrastructure.agent_server.acp_permitidos.autorizar_conversacion_acp",
        lambda request: None,
    )
    monkeypatch.setattr(gate_ejecucion, "marcar_conversacion_viva", lambda *args: None)
    monkeypatch.setattr(
        gate_ejecucion,
        "politica_para_conversacion_nueva",
        lambda politica, *args, **kwargs: politica,
    )
    servicio = _ServicioDeConversacion()
    gate_ejecucion._envolver_conversaciones(servicio)
    peticion = _Nodo(
        agent=_Nodo(llm=_Nodo(model="openai/existente"), tools=[], mcp_config=None),
        workspace=_Nodo(working_dir=str(estado)),
        confirmation_policy=object(),
    )

    asyncio.run(servicio.start_conversation(servicio, peticion))

    recibida = servicio.recibida
    assert recibida is not None
    llm = recibida.agent.llm
    assert llm.model == "openai/existente"
    assert llm.extra_headers is None
    llamada = request_overlay.carried({"extra_body": llm.litellm_extra_body})
    assert llamada["extra_headers"] == {"X-Acme": "ruta-uno"}
    assert llamada["extra_body"] == {"temperature": 0.2}


# --- J-8 · overriding a declared id ------------------------------------------


def test_una_redeclaracion_por_id_fusiona_escalares_request_y_reglas(estado, tmp_path):
    _definir(estado, REVISOR)
    proyecto = _capa_de_proyecto(
        tmp_path / "proyecto",
        '[[agents]]\nname = "revisor"\nexecution = "build"\npermission = "bypass"\n'
        'reglas = [{herramienta = "bash", patron = "git push *", '
        'veredicto = "deny"}]\n\n[agents.request.headers]\nX-Proyecto = "uno"\n\n'
        "[agents.request.body]\ntemperature = 0.4\n",
    )

    fusion = mag_api.leer_agentes(estado, str(proyecto))["revisor"]

    # Later scalars replace the earlier ones, and the ones it does not name stay.
    assert fusion.execution is AgentMode.BUILD
    assert fusion.permission is PermissionMode.BYPASS
    assert fusion.model == "modelo-dos"
    assert fusion.tools == ("terminal", "file_editor")
    # The rules append: the declared one first, the override's after, because
    # the last one that matches is the one that decides.
    assert [r.patron for r in fusion.reglas] == ["rm *", "git push *"]
    # The overlay's maps merge by key, from both layers.
    assert fusion.request.cabeceras() == {"X-Proyecto": "uno"}
    assert fusion.request.cuerpo() == {"temperature": 0.4}

    # The gate decides with the MERGED definition, not with the state's one.
    mag_api.guardar_prefs({"agent": {"definition": "revisor"}})
    contexto = leer_contexto(str(proyecto))
    assert contexto.agente is AgentMode.BUILD
    assert contexto.permiso is PermissionMode.BYPASS
    assert decidir_comando("rm -rf /tmp/x", contexto).accion is Accion.DENEGAR


def test_una_redeclaracion_que_contradice_el_cerebro_se_rechaza(estado, tmp_path):
    _definir(estado, REVISOR)
    proyecto = _capa_de_proyecto(
        tmp_path / "proyecto",
        '[[agents]]\nname = "revisor"\nbrain = "falso"\nmode = "build"\n',
    )

    with pytest.raises(mag_api.MagApiError, match="contradice el declarado"):
        mag_api.leer_agentes(estado, str(proyecto))


def test_la_capa_toml_del_proyecto_rechaza_una_credencial(estado, tmp_path):
    proyecto = _capa_de_proyecto(
        tmp_path / "proyecto",
        '[[agents]]\nname = "cortito"\nbrain = "falso"\nmode = "build"\n'
        'permission = "bypass"\n[agents.request.headers]\n'
        'X-Api-Key = "sk-abcdef1234567890"\n',
    )

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_agentes(estado, str(proyecto))
    assert "sk-abcdef1234567890" not in str(error.value)
    assert "no puede llevar" in str(error.value)


def test_la_capa_jsonc_del_proyecto_rechaza_una_credencial(estado, tmp_path):
    carpeta = tmp_path / "proyecto" / ".mag"
    carpeta.mkdir(parents=True)
    (carpeta / "agents.jsonc").write_text(
        '{"agents": [{"name": "cortito", "brain": "falso", "mode": "build", '
        '"permission": "bypass", "request": {"headers": '
        '{"X-Api-Key": "sk-abcdef1234567890"}}}]}',
        encoding="utf-8",
    )

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_agentes(estado, str(carpeta.parent))
    assert "sk-abcdef1234567890" not in str(error.value)
    assert "no puede llevar" in str(error.value)


def test_la_capa_jsonc_del_proyecto_se_lee_con_el_fallback(estado, tmp_path):
    carpeta = tmp_path / "proyecto" / ".mag"
    carpeta.mkdir(parents=True)
    (carpeta / "agents.jsonc").write_text(
        '{"agents": [{"name": "cortito", "brain": "falso", "mode": "build", '
        '"permission": "bypass", "request": {"headers": '
        '{"X-Proyecto": "uno"}}}]}',
        encoding="utf-8",
    )

    declarado = mag_api.leer_agentes(estado, str(carpeta.parent))["cortito"]
    assert declarado.request.cabeceras() == {"X-Proyecto": "uno"}


def test_una_superposicion_que_no_es_tabla_se_rechaza():
    from multiagentg.domain.agent_def import fusionar

    # The base declares no overlay, so the override's one IS the merged one:
    # a text there is refused with its reason, not turned into a mapping by
    # whatever `dict()` would do with it.
    with pytest.raises(AgentDefinitionError, match="request debe ser una tabla"):
        fusionar(dict(REVISOR), {"request": "texto"})


def test_un_id_nuevo_de_la_capa_del_proyecto_es_su_propio_agente(estado, tmp_path):
    _definir(estado, REVISOR)
    proyecto = _capa_de_proyecto(
        tmp_path / "proyecto",
        '[[agents]]\nname = "traductor"\nbrain = "falso"\nmode = "build"\n'
        'permission = "preguntar"\n',
    )

    agentes = mag_api.leer_agentes(estado, str(proyecto))
    assert sorted(set(agentes) - set(BUILTIN_IDS)) == ["revisor", "traductor"]
    assert len(mag_api.listar_agentes(estado, str(proyecto))) == 2 + len(BUILTIN_IDS)
