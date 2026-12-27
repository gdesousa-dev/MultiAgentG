"""Websearch as an agent tool: body, policy, gate, rate, accounting and registry.

What is checked here, one group per requirement of spec 015 r1:

- **the body of the tool**, which loads without the vendor: the trimmed query,
  an empty one refused before anything else, the two-layer policy, the deny
  half of the gate, the shared limiter and the one accounting;
- **the provider's key**, which never appears in an answer, a log or a
  preference file, on success and on failure;
- **the registry entry**, in a fresh vendor subprocess: registered when the
  policy is enabled (and only then), idempotent, with the published name,
  schema and annotations, and the `websearch.use` identity the execution gate
  already confirms once.

Provider clients are faked at the existing registry boundary
(`providers.ask_of`): no real provider traffic.
"""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.domain.websearch import ProviderAnswer, SearchProvider
from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    websearch_body,
    websearch_route,
)
from multiagentg.infrastructure.agent_server.limite_frecuencia import LimiteFrecuencia
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.infrastructure.agent_server.websearch_route import ACCION_DE_BUSQUEDA
from multiagentg.infrastructure.web import providers
from multiagentg.infrastructure.web.providers import PROVIDERS
from tests.multiagentg.destinos_falsos import resolver_nombres
from tests.multiagentg.plazos import PLAZO_PROCESO_S

#: The provider the tests select: there is no search key in this environment,
#: so the provider that answers is the one the test writes.
FAKE = SearchProvider(
    name="falso",
    label="Falso",
    endpoint="https://falso.example/buscar",
    secret_name="CLAVE_FALSA",
)

#: A key nobody could mistake for a real one. Every scan looks for exactly this.
SENTINEL = "clave-centinela-que-nunca-sale-015"


class Reloj:
    """A clock the test moves: the window of the limiter is measured, not slept."""

    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


@pytest.fixture(autouse=True)
def _servicios_limpios(monkeypatch):
    """Each test gets the body's ports fresh: they are handed over at mount."""
    monkeypatch.setattr(websearch_body, "_SERVICIOS", websearch_body._Servicios())


def _home(tmp_path, monkeypatch, prefs=None):
    """A state folder of the product, with `prefs.toml` written by hand."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    if prefs is not None:
        (tmp_path / "prefs.toml").write_text(prefs, encoding="utf-8")
    return tmp_path


def _provider(monkeypatch, *, ask=None):
    """The fake provider registered at the boundary, with a public DNS.

    Nothing goes out to the network: the provider is the test's, and the
    destination rule resolves its name to a public address so the rule that is
    tested is the policy's, not the DNS's.
    """
    monkeypatch.setitem(PROVIDERS, FAKE.name, FAKE)
    resolver_nombres(monkeypatch, {FAKE.endpoint.split("/")[2]: ["93.184.216.34"]})
    preguntas: list[tuple[str, str]] = []

    def preguntar(consulta, clave):
        preguntas.append((consulta, clave))
        return [] if ask is None else ask(consulta, clave)

    monkeypatch.setattr(providers, "ask_of", lambda proveedor: preguntar)
    return preguntas


def _denegar_todo(home):
    """A rule of `permisos.toml` that denies the search whatever the mode is."""
    (home / "permisos.toml").write_text(
        f'[[reglas]]\nherramienta = "{ACCION_DE_BUSQUEDA}"\n'
        'patron = "*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )


def _bandeja(monkeypatch):
    """The ONE tray of confirmations, fresh for the test."""
    bandeja = gate_ejecucion.Confirmaciones(reloj=Reloj())
    monkeypatch.setattr(gate_ejecucion, "CONFIRMACIONES", bandeja)
    return bandeja


# --- R1: the query, and an empty one before everything else -------------------


@pytest.mark.parametrize("vacia", ["", "   ", "\n\t "])
def test_an_empty_query_is_an_error_observation(vacia, tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch)
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar(vacia)
    assert respuesta.error is True
    assert respuesta.texto == "consulta vacía"
    assert preguntas == []


def test_an_empty_query_consumes_no_rate_window_and_counts_nothing(
    tmp_path, monkeypatch
):
    """An empty query stops before the gate, the provider, the rate and the ledger.

    The deny rule would answer "denegada" if the gate ran; the limiter with one
    slot proves the window is untouched because the first reservation after the
    call is still the first one.
    """
    home = _home(
        tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\nmax_per_minute = 1\n'
    )
    _denegar_todo(home)
    preguntas = _provider(monkeypatch)
    limite = LimiteFrecuencia(1, ventana_s=60, reloj=Reloj())
    uso = UsoV1()
    websearch_body.fijar_limite(limite)
    websearch_body.fijar_contabilidad(uso)
    bandeja = _bandeja(monkeypatch)

    respuesta = websearch_body.buscar("  ")

    assert respuesta.texto == "consulta vacía"
    assert preguntas == []
    assert uso.resumen() == {}
    assert bandeja.pendientes() == []
    assert limite.reservar() == 0.0
    assert limite.reservar() > 0


# --- R2: the policy in force, read per call -----------------------------------


def test_the_state_section_governs_the_call(tmp_path, monkeypatch):
    _home(
        tmp_path,
        monkeypatch,
        '[websearch]\nprovider = "falso"\ncost_per_query = 0.004\n',
    )
    preguntas = _provider(monkeypatch)
    uso = UsoV1()
    websearch_body.fijar_contabilidad(uso)
    respuesta = websearch_body.buscar("  una consulta  ")
    assert respuesta.error is False
    assert preguntas == [("una consulta", "")]
    assert uso.resumen()["websearch"]["dinero"] == pytest.approx(0.004)


def test_the_project_layer_wins_on_the_call(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    proyecto = tmp_path / "proyecto"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "prefs.toml").write_text(
        "[websearch]\nenabled = false\n", encoding="utf-8"
    )
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo", str(proyecto))
    assert respuesta.error is True
    assert "websearch.enabled" in respuesta.texto
    assert preguntas == []


def test_a_disabled_search_names_the_knob_and_asks_nobody(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, "[websearch]\nenabled = false\n")
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert "websearch.enabled" in respuesta.texto
    assert preguntas == []


def test_the_off_switch_comes_before_the_gate(tmp_path, monkeypatch):
    """A deny rule does not turn a disabled search into a denial.

    The order is policy, off, gate: with the search off the answer names the
    knob, whatever a rule would say.
    """
    home = _home(
        tmp_path, monkeypatch, '[websearch]\nenabled = false\nprovider = "falso"\n'
    )
    _denegar_todo(home)
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert "websearch.enabled" in respuesta.texto
    assert "denegada" not in respuesta.texto
    assert preguntas == []


def test_an_empty_query_is_refused_before_the_policy_is_read(
    tmp_path, monkeypatch, caplog
):
    """The empty check is first, not merely side-effect free.

    An invalid section is read with a warning (`websearch_route.py:78-80`), so
    if the empty query reached the policy it would leave that warning in the
    log. The control reads the same file on purpose: it proves the file WOULD
    warn, so the silence of the empty query is the order and not a file nobody
    read.
    """
    _home(tmp_path, monkeypatch, '[websearch]\nmax_per_minute = "x"\n')
    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        assert websearch_body.buscar("  ").texto == "consulta vacía"
        assert not any(
            "websearch invalid" in registro.getMessage() for registro in caplog.records
        )
        websearch_route.politica_de_busqueda()
        assert any(
            "websearch invalid" in registro.getMessage() for registro in caplog.records
        )


def test_an_unknown_provider_is_refused_with_the_valid_names(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "no-existe"\n')
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert "no-existe" in respuesta.texto
    assert "tavily" in respuesta.texto
    assert preguntas == []


def test_a_provider_on_a_local_address_is_not_called(tmp_path, monkeypatch):
    local = SearchProvider(
        name="local",
        label="Local",
        endpoint="http://127.0.0.1:9/buscar",
        secret_name="CLAVE_LOCAL",
    )
    monkeypatch.setitem(PROVIDERS, local.name, local)
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "local"\n')
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert "loopback" in respuesta.texto
    assert preguntas == []


# --- R4: the limiter the application already has ------------------------------


def test_the_mounted_limiter_is_the_one_the_call_uses(tmp_path, monkeypatch):
    _home(
        tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\nmax_per_minute = 1\n'
    )
    _provider(monkeypatch)
    limite = LimiteFrecuencia(10, ventana_s=60, reloj=Reloj())
    websearch_body.fijar_limite(limite)
    assert websearch_body._SERVICIOS.limite() is limite
    assert websearch_body.buscar("a").error is False
    # The same instance, re-aimed at the policy's ceiling, with the window spent.
    assert limite.maximo == 1
    assert limite.reservar() > 0


def test_the_over_rate_call_is_an_error_observation_with_retry_after(
    tmp_path, monkeypatch
):
    _home(
        tmp_path,
        monkeypatch,
        '[websearch]\nprovider = "falso"\nmax_per_minute = 1\ncost_per_query = 0.002\n',
    )
    preguntas = _provider(monkeypatch)
    uso = UsoV1()
    limite = LimiteFrecuencia(10, ventana_s=60, reloj=Reloj())
    websearch_body.fijar_limite(limite)
    websearch_body.fijar_contabilidad(uso)
    assert websearch_body.buscar("a").error is False
    respuesta = websearch_body.buscar("b")
    assert respuesta.error is True
    assert "demasiadas peticiones" in respuesta.texto
    assert "Retry-After: 60" in respuesta.texto
    # No request and no line in the accounting for the refused query.
    assert len(preguntas) == 1
    assert uso.resumen()["websearch"]["llamadas"] == 1


# --- R5: the one accounting --------------------------------------------------


def test_an_answered_query_is_counted_once_in_the_mounted_accounting(
    tmp_path, monkeypatch
):
    _home(
        tmp_path,
        monkeypatch,
        '[websearch]\nprovider = "falso"\ncost_per_query = 0.002\n',
    )
    _provider(monkeypatch)
    uso = UsoV1()
    websearch_body.fijar_contabilidad(uso)
    assert websearch_body._SERVICIOS.contabilidad() is uso
    cuerpo = json.loads(websearch_body.buscar("una consulta").texto)
    assert cuerpo["contado"] is True
    assert cuerpo["proveedor"] == "falso"
    assert cuerpo["coste"] == pytest.approx(0.002)
    assert cuerpo["resultados"] == []
    assert uso.resumen()["websearch"]["llamadas"] == 1
    assert uso.resumen()["websearch"]["dinero"] == pytest.approx(0.002)


def test_an_unwired_mount_reports_uncounted_instead_of_a_second_accumulator(
    tmp_path, monkeypatch
):
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    _provider(monkeypatch)
    assert websearch_body._SERVICIOS.contabilidad() is None
    cuerpo = json.loads(websearch_body.buscar("algo").texto)
    assert cuerpo["contado"] is False


# --- The text of an observation ----------------------------------------------


UNO = {"titulo": "Uno", "url": "https://uno.example/ñ", "resumen": "r1"}
DOS = {"titulo": "Dos", "url": "https://dos.example/", "resumen": ""}
UNO_ESCRITO = '{"titulo": "Uno", "url": "https://uno.example/ñ", "resumen": "r1"}'
DOS_ESCRITO = '{"titulo": "Dos", "url": "https://dos.example/", "resumen": ""}'


@pytest.mark.parametrize(
    ("enlaces", "escritos"),
    [
        ([], "[]"),
        ([UNO], f"[{UNO_ESCRITO}]"),
        ([UNO, DOS], f"[{UNO_ESCRITO}, {DOS_ESCRITO}]"),
    ],
)
def test_a_summary_is_read_before_the_links_and_the_count_last(
    enlaces, escritos, tmp_path, monkeypatch
):
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    _provider(monkeypatch, ask=lambda c, k: ProviderAnswer(enlaces, "Año nuevo"))
    assert websearch_body.buscar("algo").texto == (
        f'{{"resumen": "Año nuevo", "resultados": {escritos}, '
        '"proveedor": "falso", "coste": null, "contado": false}'
    )


def test_an_answer_without_a_summary_keeps_its_sorted_text(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    _provider(monkeypatch, ask=lambda c, k: [UNO])
    assert websearch_body.buscar("algo").texto == (
        '{"contado": false, "coste": null, "proveedor": "falso", "resultados": '
        '[{"resumen": "r1", "titulo": "Uno", "url": "https://uno.example/ñ"}]}'
    )


# --- R3: the deny half of the gate, and the one confirmation ------------------


class _Datos:
    def __init__(self, **campos):
        self.__dict__.update(campos)


class _Accion:
    """The action event the execution gate reads: tool name, action and risk."""

    def __init__(self, consulta="algo", tool_name=None):
        self.tool_name = tool_name or websearch_body.TOOL_NAME
        self.id = "a1"
        self.security_risk = "UNKNOWN"
        self.action = _Datos(query=consulta)


class _Herramienta:
    def __init__(self, solo_lectura):
        self.annotations = _Datos(readOnlyHint=solo_lectura)


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


def test_the_resource_of_the_search_tool_is_the_published_identity_and_the_query():
    assert gate_ejecucion._recurso_de_websearch(_Accion("una consulta")) == (
        ACCION_DE_BUSQUEDA,
        "una consulta",
    )


def test_another_tool_does_not_consume_the_rule_of_the_search():
    assert gate_ejecucion._recurso_de_websearch(_Accion(tool_name="otra")) is None


def test_an_action_without_a_query_brings_no_resource():
    accion = _Accion()
    accion.action = _Datos()
    assert gate_ejecucion._recurso_de_websearch(accion) is None


def test_the_pattern_looks_at_the_query_not_at_the_name_of_the_tool():
    herramientas = {websearch_body.TOOL_NAME: _Herramienta(False)}
    reglas = (Regla(ACCION_DE_BUSQUEDA, "*documentacion*", "allow"),)
    decision = gate_ejecucion.decidir_accion(
        herramientas, _Accion("otra cosa"), _contexto(reglas=reglas)
    )
    assert decision.accion is Accion.CONFIRMAR
    # The positive control: a pattern the query matches DOES allow it, so the
    # test fails if the pattern is not matched against the query at all.
    positivo = (Regla(ACCION_DE_BUSQUEDA, "*otra*", "allow"),)
    decision = gate_ejecucion.decidir_accion(
        herramientas, _Accion("otra cosa"), _contexto(reglas=positivo)
    )
    assert decision.accion is Accion.PERMITIR


def test_a_deny_rule_denies_the_action_of_the_search_tool():
    """The identity reaches `decidir_accion`, the gate of the agent, too."""
    herramientas = {websearch_body.TOOL_NAME: _Herramienta(False)}
    reglas = (Regla(ACCION_DE_BUSQUEDA, "*", "deny"),)
    decision = gate_ejecucion.decidir_accion(
        herramientas, _Accion("algo"), _contexto(reglas=reglas)
    )
    assert decision.accion is Accion.DENEGAR
    assert ACCION_DE_BUSQUEDA in decision.motivo


@pytest.mark.parametrize("permiso", ("preguntar", "automatico", "bypass"))
def test_a_deny_rule_denies_the_search_in_every_mode(permiso, tmp_path, monkeypatch):
    home = _home(
        tmp_path,
        monkeypatch,
        f'[agent]\nmode = "build"\npermission = "{permiso}"\n'
        '[websearch]\nprovider = "falso"\n',
    )
    _denegar_todo(home)
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert "denegada" in respuesta.texto
    assert preguntas == []


def test_plan_mode_denies_the_search_because_it_is_not_a_read(tmp_path, monkeypatch):
    _home(
        tmp_path,
        monkeypatch,
        '[agent]\nmode = "plan"\npermission = "bypass"\n'
        '[websearch]\nprovider = "falso"\n',
    )
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert "plan" in respuesta.texto
    assert preguntas == []


def test_an_allow_rule_dispenses_the_confirmation_and_the_call_goes_once(
    tmp_path, monkeypatch
):
    home = _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    (home / "permisos.toml").write_text(
        f'[[reglas]]\nherramienta = "{ACCION_DE_BUSQUEDA}"\n'
        'patron = "*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is False
    assert preguntas == [("algo", "")]


def test_the_body_never_opens_a_second_confirmation(tmp_path, monkeypatch):
    """What the default mode would ask for is the vendor gate's to ask.

    The body proceeds with the query and leaves the ONE tray empty: a second
    confirmation opened here would be one nobody answers.
    """
    _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    bandeja = _bandeja(monkeypatch)
    preguntas = _provider(monkeypatch)
    respuesta = websearch_body.buscar("algo")
    assert respuesta.error is False
    assert preguntas == [("algo", "")]
    assert bandeja.pendientes() == []


# --- R6: the policy is read per call -----------------------------------------


def test_a_registered_tool_stops_at_the_per_call_disable(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    preguntas = _provider(monkeypatch)
    assert websearch_body.buscar("a").error is False
    (home / "prefs.toml").write_text(
        '[websearch]\nenabled = false\nprovider = "falso"\n', encoding="utf-8"
    )
    respuesta = websearch_body.buscar("b")
    assert respuesta.error is True
    assert "websearch.enabled" in respuesta.texto
    assert len(preguntas) == 1


# --- R7: the key of the provider never leaves --------------------------------


def _instantanea(carpeta):
    """Every file of the folder with its bytes, to prove nothing was written."""
    return {
        ruta.relative_to(carpeta): ruta.read_bytes()
        for ruta in sorted(carpeta.rglob("*"))
        if ruta.is_file()
    }


def test_a_successful_query_never_carries_the_key(tmp_path, monkeypatch, caplog):
    home = _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    monkeypatch.setenv(FAKE.secret_name, SENTINEL)
    visto: list[str] = []
    _provider(
        monkeypatch,
        ask=lambda consulta, clave: visto.append(clave) or [{"titulo": "T"}],
    )
    antes = _instantanea(home)
    with caplog.at_level(logging.DEBUG):
        respuesta = websearch_body.buscar("algo")
    assert respuesta.error is False
    # The key reaches the provider's client through its declared secret name...
    assert visto == [SENTINEL]
    # ...and not the observation, the logs or any preference file.
    assert SENTINEL not in respuesta.texto
    assert all(SENTINEL not in registro.getMessage() for registro in caplog.records)
    assert _instantanea(home) == antes


def test_a_failing_provider_is_redacted_before_the_observation(
    tmp_path, monkeypatch, caplog
):
    home = _home(tmp_path, monkeypatch, '[websearch]\nprovider = "falso"\n')
    monkeypatch.setenv(FAKE.secret_name, SENTINEL)

    def fallar(consulta, clave):
        raise RuntimeError(f"el proveedor no respondió con la clave {clave}")

    _provider(monkeypatch, ask=fallar)
    antes = _instantanea(home)
    with caplog.at_level(logging.DEBUG):
        respuesta = websearch_body.buscar("algo")
    assert respuesta.error is True
    assert SENTINEL not in respuesta.texto
    assert "[redacted]" in respuesta.texto
    assert all(SENTINEL not in registro.getMessage() for registro in caplog.records)
    assert _instantanea(home) == antes


# --- The real vendor: the registry entry, in a fresh process ------------------

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import logging
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from openhands.sdk.agent import base
from openhands.sdk.tool import Tool
from openhands.sdk.tool.registry import list_registered_tools, resolve_tool

from multiagentg.application.command_gate import ContextoDePuerta
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server import (
    agent_server as montaje,
)
from multiagentg.infrastructure.agent_server import gate_ejecucion, websearch_body, websearch_tool
from multiagentg.infrastructure.agent_server.websearch_route import ACCION_DE_BUSQUEDA
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.web import providers

datos = Path(sys.argv[1])
datos.mkdir(parents=True, exist_ok=True)
registros = []


class Captura(logging.Handler):
    def emit(self, record):
        registros.append(record.getMessage())


for nombre in ("multiagentg.agent_server", "openhands.sdk.tool.registry"):
    puerto = logging.getLogger(nombre)
    puerto.addHandler(Captura())
    puerto.setLevel(logging.DEBUG)

# The destination rule keeps its real check; only the DNS answer is the test's,
# so nothing depends on the network of the machine.
destinos._resolver = lambda host, puerto: ["93.184.216.34"]

app = montaje.create_app(auth_token="t" * 32, conversations_path=datos / "conv")
with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as cliente:
    cliente.get("/api/server_info")

salida = {
    # Nothing about the tool is warned at startup: the tolerance only speaks
    # when a profile or a conversation names a tool this server does not have.
    "avisos_del_arranque": [r for r in registros if "websearch" in r.lower()],
    "registrada": websearch_tool.TOOL_NAME in list_registered_tools(),
    # The limiter and the accounting are THE ones the application mounts.
    "contabilidad": websearch_body._SERVICIOS.contabilidad() is getattr(app.state, "uso_v1", None),
    "limite": websearch_body._SERVICIOS.limite() is getattr(app.state, "limite_investigar", None),
    # Installing again is a no-op: no duplicate warning from the registry.
    "instalar": [websearch_tool.install(), websearch_tool.install()],
    "duplicados": [r for r in registros if "Duplicate tool name" in r],
}

if salida["registrada"]:
    herramientas = resolve_tool(Tool(name=websearch_tool.TOOL_NAME), None)
    salida["resuelta"] = [h.name for h in herramientas]
    herramienta = herramientas[0]
    esquema = herramienta.to_openai_tool()["function"]
    salida["esquema_nombre"] = esquema["name"]
    salida["esquema_requeridos"] = esquema["parameters"]["required"]
    salida["esquema_propiedades"] = sorted(esquema["parameters"]["properties"])
    salida["accion_campos"] = sorted(websearch_tool.WebsearchAction.model_fields)
    anotaciones = herramienta.annotations
    salida["anotaciones"] = [
        anotaciones.readOnlyHint,
        anotaciones.destructiveHint,
        anotaciones.idempotentHint,
        anotaciones.openWorldHint,
    ]
    # The executor is the tool's only runtime entry: an empty query comes back
    # as an error observation, and an answered one as the JSON of the body.
    providers.ask_of = lambda proveedor: lambda consulta, clave: []
    vacia = herramienta.executor(websearch_tool.WebsearchAction(query="   "), None)
    salida["ejecuta_vacia"] = [vacia.is_error, vacia.text]
    contestada = herramienta.executor(
        websearch_tool.WebsearchAction(query="consulta"), None
    )
    salida["ejecuta_contada"] = [
        contestada.is_error,
        json.loads(contestada.text)["contado"],
    ]

    class Accion:
        def __init__(self, consulta):
            self.tool_name = websearch_tool.TOOL_NAME
            self.id = "a1"
            self.security_risk = "UNKNOWN"
            self.action = type("Datos", (), {"query": consulta})()

    mapa = {h.name: h for h in herramientas}

    def contexto(**extra):
        return ContextoDePuerta(
            agente=AgentMode.BUILD, permiso=PermissionMode.PREGUNTAR, **extra
        )

    accion = Accion("consulta")
    salida["identidad"] = list(gate_ejecucion._recurso_de_websearch(accion))
    salida["accion_publicada"] = ACCION_DE_BUSQUEDA
    salida["sin_regla"] = gate_ejecucion.decidir_accion(mapa, accion, contexto()).accion.value
    salida["con_allow"] = gate_ejecucion.decidir_accion(
        mapa, accion, contexto(reglas=(Regla(ACCION_DE_BUSQUEDA, "*", "allow"),))
    ).accion.value
    salida["con_deny"] = gate_ejecucion.decidir_accion(
        mapa, accion, contexto(reglas=(Regla(ACCION_DE_BUSQUEDA, "*", "deny"),))
    ).accion.value
    try:
        resolve_tool(Tool(name=websearch_tool.TOOL_NAME, params={"extra": 1}), None)
        salida["parametros"] = "accepted"
    except ValueError as exc:
        salida["parametros"] = str(exc)
    # The one confirmation is the vendor gate's: the body proceeds with the
    # query and leaves the tray empty.
    bandeja = gate_ejecucion.CONFIRMACIONES
    respuesta = websearch_body.buscar("consulta")
    salida["bandeja"] = len(bandeja.pendientes())
    try:
        salida["cuerpo"] = json.loads(respuesta.texto)
    except ValueError:
        salida["cuerpo"] = {"texto": respuesta.texto}
else:
    # A profile or a conversation that names the tool resolves through this
    # same call: exactly one warning of the existing tolerance, and no tool.
    salida["resuelta_apagada"] = [
        h.name for h in base.resolve_tool(Tool(name=websearch_tool.TOOL_NAME), None)
    ]
    salida["tolerancia"] = [r for r in registros if "no está registrada" in r]

print("RESULTADO " + json.dumps(salida))
"""


def _sonda(tmp_path, prefs=""):
    home = tmp_path / "home"
    home.mkdir()
    if prefs:
        (home / "prefs.toml").write_text(prefs, encoding="utf-8")
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    entorno.pop("TAVILY_API_KEY", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp_path / "datos")],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-5000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def sonda_encendida(tmp_path_factory):
    return _sonda(
        tmp_path_factory.mktemp("encendida"), prefs="[websearch]\nenabled = true\n"
    )


@pytest.fixture(scope="module")
def sonda_apagada(tmp_path_factory):
    return _sonda(
        tmp_path_factory.mktemp("apagada"), prefs="[websearch]\nenabled = false\n"
    )


def test_the_enabled_policy_registers_it_and_installing_twice_is_a_no_op(
    sonda_encendida,
):
    assert sonda_encendida["registrada"] is True
    assert sonda_encendida["instalar"] == [True, True]
    assert sonda_encendida["duplicados"] == []


def test_the_disabled_policy_leaves_the_name_unregistered(sonda_apagada):
    assert sonda_apagada["registrada"] is False
    assert sonda_apagada["instalar"] == [False, False]
    assert sonda_apagada["resuelta_apagada"] == []


def test_a_profile_that_names_the_unregistered_tool_gets_one_warning(sonda_apagada):
    assert len(sonda_apagada["tolerancia"]) == 1
    assert "no está registrada" in sonda_apagada["tolerancia"][0]


def test_installation_emits_no_new_warning(sonda_encendida, sonda_apagada):
    """Installing is silent: the tolerance is the only one that speaks."""
    assert sonda_encendida["avisos_del_arranque"] == []
    assert sonda_apagada["avisos_del_arranque"] == []


def test_the_published_name_schema_and_annotations(sonda_encendida):
    assert sonda_encendida["resuelta"] == ["websearch"]
    assert sonda_encendida["esquema_nombre"] == "websearch"
    # One operand, and it is required. `summary` is the vendor's meta-field
    # every action schema carries (tool.py:711-717), not a second operand.
    assert sonda_encendida["esquema_requeridos"] == ["query"]
    assert sonda_encendida["esquema_propiedades"] == ["query", "summary"]
    assert sonda_encendida["accion_campos"] == ["query"]
    # readOnlyHint, destructiveHint, idempotentHint, openWorldHint
    assert sonda_encendida["anotaciones"] == [False, False, False, True]


def test_the_mount_hands_over_the_one_limiter_and_the_one_accounting(
    sonda_encendida,
):
    assert sonda_encendida["contabilidad"] is True
    assert sonda_encendida["limite"] is True


def test_the_websearch_use_identity_is_the_one_confirmed_once(sonda_encendida):
    assert sonda_encendida["accion_publicada"] == "websearch.use"
    assert sonda_encendida["identidad"] == ["websearch.use", "consulta"]
    assert sonda_encendida["sin_regla"] == "confirmar"
    assert sonda_encendida["con_allow"] == "permitir"
    assert sonda_encendida["con_deny"] == "denegar"
    # The body never asked a second time, and the query was counted once.
    assert sonda_encendida["bandeja"] == 0
    assert sonda_encendida["cuerpo"]["contado"] is True


def test_a_profile_parameter_is_refused(sonda_encendida):
    assert "does not accept parameters" in sonda_encendida["parametros"]


def test_the_executor_is_the_runtime_entry(sonda_encendida):
    """Dropping `is_error=respuesta.error` or the query trim would fail here."""
    assert sonda_encendida["ejecuta_vacia"] == [True, "consulta vacía"]
    assert sonda_encendida["ejecuta_contada"] == [False, True]
