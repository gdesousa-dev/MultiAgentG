"""The web search policy: provider, rate, off switch and per-query cost (B-41).

Four things are checked, one per surface the product already had:

- **provider selection**, with a fake provider registered for the test (there is
  no search key in this environment and nothing is invented: the fake answers
  what the test writes);
- **the rate**, which cuts a query with the limiter the product already has —
  `LimiteFrecuencia` with `exigir_cupo`, not a copy of it;
- **the off switch**, which leaves the machine before anyone is asked;
- **the per-query cost**, which lands in the one accounting (`UsoV1`) and reads
  back with the price declared or with none.

The gate is checked the way `test_gate_webfetch.py` checks the web tool: a
`websearch.use` rule of `permisos.toml` denies it in every mode, an `allow` one
dispenses the confirmation, and without a rule the mode decides.
"""

import json
import urllib.parse
from typing import Any, cast

import pytest
from fastapi import HTTPException

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_herramienta,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.domain.websearch import (
    ProviderAnswer,
    SearchProvider,
    WebsearchPolicy,
    WebsearchPolicyError,
)
from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    websearch_route,
)
from multiagentg.infrastructure.agent_server.limite_frecuencia import (
    LimiteFrecuencia,
    exigir_cupo,
)
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.infrastructure.agent_server.websearch_route import (
    ACCION_DE_BUSQUEDA as ACTION,
)
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.web import providers, providers_http
from multiagentg.infrastructure.web.providers import (
    PROVIDERS,
    TAVILY,
    ask_of,
    names,
    provider_of,
)
from multiagentg.infrastructure.web.search import (
    SearchAnswer,
    SearchBlocked,
    SearchOff,
    UnknownProvider,
    key_of,
    provider_for,
    reason_if_off,
    run,
)
from tests.multiagentg.destinos_falsos import resolver_nombres

#: The identity a rule of `permisos.toml` names a web search with (B-41). It is
#: imported from the module that applies it, so a rename cannot leave the tests
#: naming an action nobody decides.

#: The fake provider the tests select: there is no search key in this
#: environment, so the provider that answers is the one the test writes.
FAKE = SearchProvider(
    name="falso",
    label="Falso",
    endpoint="https://falso.example/buscar",
    secret_name="CLAVE_FALSA",
)


# --- The policy model --------------------------------------------------------


def test_the_default_policy_is_what_the_route_already_applied():
    policy = WebsearchPolicy()
    assert policy.enabled is True
    assert policy.provider == "tavily"
    assert policy.max_per_minute == 10
    assert policy.cost_per_query is None


def test_the_policy_reads_every_knob_and_ignores_what_it_does_not_know():
    policy = WebsearchPolicy.from_dict(
        {
            "enabled": False,
            "provider": "FALSO",
            "max_per_minute": 3,
            "cost_per_query": 0.004,
            "una clave que no existe": 1,
        }
    )
    assert policy.enabled is False
    assert policy.provider == "falso"
    assert policy.max_per_minute == 3
    assert policy.cost_per_query == pytest.approx(0.004)


def test_a_policy_with_a_zero_query_cost_is_a_free_provider_not_a_missing_price():
    policy = WebsearchPolicy.from_dict({"cost_per_query": 0})
    assert policy.cost_per_query == 0.0
    assert policy.payload()["cost_per_query"] == 0.0


@pytest.mark.parametrize(
    ("bloque", "clave"),
    [
        ({"enabled": "si"}, "enabled"),
        ({"provider": ""}, "provider"),
        ({"max_per_minute": 0}, "max_per_minute"),
        ({"max_per_minute": True}, "max_per_minute"),
        ({"cost_per_query": "caro"}, "cost_per_query"),
        ({"cost_per_query": -1}, "cost_per_query"),
    ],
)
def test_a_knob_that_is_not_what_it_is_says_which_one(bloque, clave):
    with pytest.raises(WebsearchPolicyError, match=clave):
        WebsearchPolicy.from_dict(bloque)


# --- The registry of providers -----------------------------------------------


def test_the_registry_has_six_providers_and_stable_names():
    assert names() == (
        "claude-agent",
        "exa",
        "firecrawl",
        "parallel",
        "tavily",
        "tinyfish",
    )
    assert provider_of("TAVILY") is TAVILY
    assert TAVILY.endpoint == "https://api.tavily.com/search"
    assert TAVILY.secret_name == "TAVILY_API_KEY"
    declarados = {}
    for nombre in names():
        proveedor = provider_of(nombre)
        assert proveedor is not None
        declarados[nombre] = (proveedor.endpoint, proveedor.secret_name)
    assert declarados == {
        "claude-agent": ("", ""),
        "exa": ("https://api.exa.ai/search", "EXA_API_KEY"),
        "firecrawl": ("https://api.firecrawl.dev/v2/search", "FIRECRAWL_API_KEY"),
        "parallel": ("https://api.parallel.ai/v1/search", "PARALLEL_API_KEY"),
        "tavily": ("https://api.tavily.com/search", "TAVILY_API_KEY"),
        "tinyfish": ("https://api.search.tinyfish.ai", "TINYFISH_API_KEY"),
    }


def test_a_provider_that_does_not_exist_names_the_valid_ones():
    with pytest.raises(UnknownProvider, match="tavily"):
        provider_for(WebsearchPolicy(provider="de pago que no existe"))


def test_the_client_of_the_real_provider_is_the_one_the_product_already_has(
    monkeypatch,
):
    """`ask_of` for Tavily is `investigar`: no second client is written here."""
    visto: list[tuple] = []

    def urlopen_falso(pedido, *args, **kwargs):
        visto.append((pedido.full_url, pedir_autorizacion(pedido)))
        return _Respuesta(b'{"results": []}')

    monkeypatch.setattr("urllib.request.urlopen", urlopen_falso)
    monkeypatch.setenv("TAVILY_API_KEY", "clave-de-mentira")
    resultados = ask_of(TAVILY)("una consulta", "clave-de-mentira")
    assert resultados == []
    assert visto[0][0] == "https://api.tavily.com/search"
    assert visto[0][1] == "Bearer clave-de-mentira"


def pedir_autorizacion(pedido) -> str:
    return str(pedido.headers.get("Authorization", ""))


class _Respuesta:
    status = 200
    headers = None

    def __init__(self, cuerpo):
        self._cuerpo = cuerpo

    def read(self):
        return self._cuerpo

    def read1(self, n):
        trozo, self._cuerpo = self._cuerpo[:n], self._cuerpo[n:]
        return trozo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


# --- The off switch: nobody is asked -----------------------------------------


def test_the_off_switch_names_the_knob():
    assert reason_if_off(WebsearchPolicy()) == ""
    motivo = reason_if_off(WebsearchPolicy(enabled=False))
    assert "websearch.enabled" in motivo


def test_with_the_search_off_nobody_is_asked_and_nothing_is_counted(monkeypatch):
    monkeypatch.setitem(PROVIDERS, FAKE.name, FAKE)
    preguntas: list[str] = []
    contadas: list[tuple] = []
    with pytest.raises(SearchOff, match=r"websearch\.enabled"):
        run(
            "algo",
            WebsearchPolicy(enabled=False),
            ask=lambda consulta, clave: preguntas.append(consulta) or [],
            ledger=lambda *args: contadas.append(args),
        )
    assert preguntas == []
    assert contadas == []


# --- Provider selection, with a fake provider --------------------------------


def _falso(monkeypatch, *, con_resolver=True):
    """The fake provider registered, with a DNS that resolves it to a public
    address so the destination rule is the one being tested and nothing goes out
    to the network."""
    monkeypatch.setitem(PROVIDERS, FAKE.name, FAKE)
    if con_resolver:
        resolver_nombres(monkeypatch, {FAKE.endpoint.split("/")[2]: ["93.184.216.34"]})


def test_the_policy_selects_the_provider_and_the_fake_one_answers(monkeypatch):
    _falso(monkeypatch)
    vistas: list[tuple[str, str]] = []

    def preguntar(consulta, clave):
        vistas.append((consulta, clave))
        return [{"titulo": "T", "url": "https://falso.example/1", "resumen": "R"}]

    respuesta = run(
        "  una consulta  ",
        WebsearchPolicy(provider="falso"),
        ask=preguntar,
        environ={"CLAVE_FALSA": "secreta"},
    )
    assert isinstance(respuesta, SearchAnswer)
    assert respuesta.provider == "falso"
    assert respuesta.query == "una consulta"
    assert respuesta.results[0]["url"] == "https://falso.example/1"
    assert vistas == [("una consulta", "secreta")]
    assert respuesta.payload()["proveedor"] == "falso"


def test_the_answer_never_carries_the_key(monkeypatch):
    _falso(monkeypatch)
    respuesta = run(
        "algo",
        WebsearchPolicy(provider="falso"),
        ask=lambda consulta, clave: [{"titulo": "T"}],
        environ={"CLAVE_FALSA": "secreta"},
    )
    carga = respuesta.payload()
    assert "secreta" not in str(carga)
    assert key_of(FAKE, {"CLAVE_FALSA": "secreta"}) == "secreta"
    assert key_of(FAKE, {}) == ""


def test_a_provider_that_does_not_exist_is_refused_with_the_valid_names(monkeypatch):
    _falso(monkeypatch)
    with pytest.raises(
        UnknownProvider, match="exa, falso, firecrawl, parallel, tavily, tinyfish"
    ):
        run("algo", WebsearchPolicy(provider="otro"), ask=lambda c, k: [])


# --- The direct providers through the pipeline --------------------------------


#: What each direct provider answers when it has nothing, in its own shape.
VACIA = {
    "exa": {"results": []},
    "firecrawl": {"success": True, "data": {"web": []}},
    "parallel": {"results": []},
    "tinyfish": {"results": []},
}


def _directo(monkeypatch, nombre, fallo=None):
    """The direct provider registered, its DNS public and its transport fake.

    Nothing leaves the machine: the destination rule sees a public address and
    the opener is the test's, which answers each provider's empty shape or the
    failure the test names.
    """
    proveedor = provider_of(nombre)
    assert proveedor is not None, f"{nombre} is not registered"
    host = urllib.parse.urlsplit(proveedor.endpoint).hostname
    assert host is not None
    resolver_nombres(monkeypatch, {host: ["93.184.216.34"]})
    pedidos = []

    def abrir(pedido, plazo):
        pedidos.append(pedido)
        if isinstance(fallo, BaseException):
            raise fallo
        return _Respuesta(json.dumps(VACIA[nombre]).encode())

    monkeypatch.setattr(providers_http, "_open", abrir)
    return proveedor, pedidos


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel", "tinyfish"])
def test_ask_of_dispatches_each_direct_provider(monkeypatch, nombre):
    proveedor, pedidos = _directo(monkeypatch, nombre)
    assert ask_of(proveedor)("una consulta", "clave") == []
    assert len(pedidos) == 1
    assert urllib.parse.urlsplit(pedidos[0].full_url).hostname == (
        urllib.parse.urlsplit(proveedor.endpoint).hostname
    )
    # Each name gets its own protocol, not another provider's client: the one
    # GET is TinyFish's, and the body of each POST is its own.
    marca = {
        "exa": "contents",
        "firecrawl": "limit",
        "parallel": "search_queries",
        "tinyfish": None,
    }[nombre]
    assert pedidos[0].get_method() == ("GET" if nombre == "tinyfish" else "POST")
    if marca is not None:
        assert marca in json.loads(pedidos[0].data.decode("utf-8"))


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel", "tinyfish"])
def test_each_direct_answer_is_counted_once_even_when_empty(monkeypatch, nombre):
    proveedor, _ = _directo(monkeypatch, nombre)
    uso = UsoV1()
    respuesta = run(
        "algo",
        WebsearchPolicy(provider=nombre, cost_per_query=0.003),
        ask=ask_of(proveedor),
        provider=proveedor,
        ledger=_contabilidad(uso),
        environ={proveedor.secret_name: "clave"},
    )
    assert respuesta.results == []
    assert respuesta.counted is True
    assert respuesta.cost == pytest.approx(0.003)
    assert uso.resumen()["websearch"]["llamadas"] == 1
    assert uso.resumen()["websearch"]["dinero"] == pytest.approx(0.003)


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel", "tinyfish"])
def test_a_direct_provider_without_declared_price_is_counted_with_no_money(
    monkeypatch, nombre
):
    proveedor, _ = _directo(monkeypatch, nombre)
    uso = UsoV1()
    respuesta = run(
        "algo",
        WebsearchPolicy(provider=nombre),
        ask=ask_of(proveedor),
        provider=proveedor,
        ledger=_contabilidad(uso),
        environ={proveedor.secret_name: "clave"},
    )
    assert respuesta.cost is None
    resumen = uso.resumen()["websearch"]
    assert resumen["llamadas"] == 1
    assert resumen["dinero"] is None
    assert resumen["llamadas_con_precio"] == 0


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel", "tinyfish"])
def test_a_transport_error_of_a_direct_provider_is_not_counted(monkeypatch, nombre):
    proveedor, _ = _directo(
        monkeypatch, nombre, fallo=ConnectionRefusedError("sin ruta")
    )
    uso = UsoV1()
    with pytest.raises(providers_http.ProviderSearchError):
        run(
            "algo",
            WebsearchPolicy(provider=nombre),
            ask=ask_of(proveedor),
            provider=proveedor,
            ledger=_contabilidad(uso),
            environ={proveedor.secret_name: "clave"},
        )
    assert uso.totales()["llamadas"] == 0


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel"])
def test_a_missing_key_of_a_direct_provider_is_not_counted(monkeypatch, nombre):
    proveedor, pedidos = _directo(monkeypatch, nombre)
    uso = UsoV1()
    with pytest.raises(providers_http.ProviderSearchError):
        run(
            "algo",
            WebsearchPolicy(provider=nombre),
            ask=ask_of(proveedor),
            provider=proveedor,
            ledger=_contabilidad(uso),
            environ={},
        )
    assert pedidos == []
    assert uso.totales()["llamadas"] == 0


# --- A provider that is a process of this machine ----------------------------


#: What a process provider of the test answers: a summary and its links.
ENLACE = {"titulo": "Título", "url": "https://uno.example/ñ", "resumen": ""}


def test_the_transport_of_a_provider_is_one_of_two():
    assert TAVILY.transport == "https"
    assert PROVIDERS["claude-agent"].transport == "claude-process"
    with pytest.raises(ValueError, match="transport"):
        SearchProvider("x", "X", "", "", transport=cast(Any, "carrier-pigeon"))


@pytest.mark.parametrize(
    ("endpoint", "secreto", "transporte"),
    [
        ("https://x.example", "", "https"),
        ("", "CLAVE", "https"),
        ("https://x.example", "", "claude-process"),
        ("", "CLAVE", "claude-process"),
    ],
)
def test_a_provider_declares_what_its_transport_has(endpoint, secreto, transporte):
    with pytest.raises(ValueError, match="endpoint"):
        SearchProvider("x", "X", endpoint, secreto, transport=transporte)


def _sin_destino(monkeypatch):
    """The destination rule fails the test when somebody asks it anything."""

    def preguntada(url):
        raise AssertionError(f"the destination rule was asked about {url!r}")

    monkeypatch.setattr(destinos, "motivo_de_bloqueo_web", preguntada)


def test_a_process_provider_has_no_destination_and_no_key(monkeypatch):
    _sin_destino(monkeypatch)
    vistas: list[tuple[str, str]] = []
    uso = UsoV1()

    def preguntar(consulta, clave):
        vistas.append((consulta, clave))
        return ProviderAnswer(results=[ENLACE], summary="Un resumen")

    respuesta = run(
        "  algo  ",
        WebsearchPolicy(provider="claude-agent", cost_per_query=0.5),
        ask=preguntar,
        ledger=_contabilidad(uso),
        environ={"": "never-read", "ANTHROPIC_API_KEY": "never-read"},
    )
    assert vistas == [("algo", "")]
    assert respuesta.results == [ENLACE]
    assert respuesta.summary == "Un resumen"
    assert respuesta.provider == "claude-agent"
    assert uso.resumen()["websearch"]["llamadas"] == 1
    assert uso.resumen()["websearch"]["dinero"] == pytest.approx(0.5)


def test_the_summary_travels_whatever_the_provider_is_called(monkeypatch):
    _falso(monkeypatch)
    respuesta = run(
        "algo",
        WebsearchPolicy(provider="falso"),
        ask=lambda c, k: ProviderAnswer(results=[], summary=""),
    )
    assert respuesta.summary == ""
    assert next(iter(respuesta.payload())) == "resumen"


def test_the_process_provider_keeps_the_switch_and_the_rate(monkeypatch):
    preguntas: list[str] = []
    uso = UsoV1()

    def preguntar(consulta, clave):
        preguntas.append(consulta)
        return ProviderAnswer(summary="")

    with pytest.raises(SearchOff):
        run(
            "a",
            WebsearchPolicy(enabled=False, provider="claude-agent"),
            ask=preguntar,
            ledger=_contabilidad(uso),
        )
    assert preguntas == []
    limite = _cupo(1)
    politica = WebsearchPolicy(provider="claude-agent")
    run("a", politica, ask=preguntar, limiter=limite, ledger=_contabilidad(uso))
    with pytest.raises(HTTPException):
        run("b", politica, ask=preguntar, limiter=limite, ledger=_contabilidad(uso))
    assert preguntas == ["a"]
    assert uso.totales()["llamadas"] == 1


@pytest.mark.parametrize("nombre", ["claude", "claude-agents", "claude agent"])
def test_only_the_exact_name_selects_the_process_provider(nombre):
    assert WebsearchPolicy().provider == "tavily"
    with pytest.raises(UnknownProvider):
        provider_for(WebsearchPolicy(provider=nombre))


def test_a_list_answer_keeps_the_body_it_always_had(monkeypatch):
    _falso(monkeypatch)
    respuesta = run(
        "algo", WebsearchPolicy(provider="falso"), ask=lambda c, k: [ENLACE]
    )
    assert respuesta.summary is None
    assert json.dumps(respuesta.payload(), ensure_ascii=False) == (
        '{"resultados": [{"titulo": "Título", "url": "https://uno.example/ñ", '
        '"resumen": ""}], "proveedor": "falso", "coste": null}'
    )


@pytest.mark.parametrize("cuantos", [0, 1, 3])
def test_the_body_of_a_summarised_answer_starts_with_its_summary(cuantos):
    enlaces = [ENLACE] * cuantos
    carga = SearchAnswer(
        provider="claude-agent", query="q", results=enlaces, summary="Año"
    ).payload()
    assert list(carga) == ["resumen", "resultados", "proveedor", "coste"]
    assert carga == {
        "resumen": "Año",
        "resultados": enlaces,
        "proveedor": "claude-agent",
        "coste": None,
    }


# --- The rate limit: the limiter the product already has ---------------------


class Reloj:
    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


def _cupo(maximo=2):
    """The limiter of a window, as the port `run` consumes it: ONE limiter."""
    limite = LimiteFrecuencia(maximo, ventana_s=60, reloj=Reloj())
    return lambda: exigir_cupo(limite)


def test_the_rate_cuts_the_query_and_the_provider_is_not_called(monkeypatch):
    _falso(monkeypatch)
    preguntas: list[str] = []
    limite = _cupo(2)
    for consulta in ("a", "b"):
        run(
            consulta,
            WebsearchPolicy(provider="falso"),
            ask=lambda c, k: preguntas.append(c) or [],
            limiter=limite,
        )
    with pytest.raises(HTTPException) as denegado:
        run(
            "c",
            WebsearchPolicy(provider="falso"),
            ask=lambda c, k: preguntas.append(c) or [],
            limiter=limite,
        )
    assert denegado.value.status_code == 429
    assert int(cast(dict, denegado.value.headers)["Retry-After"]) == 60
    assert preguntas == ["a", "b"]


def test_the_ceiling_of_the_same_limiter_follows_the_policy():
    from multiagentg.infrastructure.agent_server.limite_frecuencia import (
        ajustar_a_la_politica,
    )

    limite = LimiteFrecuencia(10, ventana_s=60, reloj=Reloj())
    assert limite.reservar() == 0.0
    ajustar_a_la_politica(limite, WebsearchPolicy(max_per_minute=1))
    assert limite.reservar() > 0  # the mark already spent stays spent
    ajustar_a_la_politica(limite, WebsearchPolicy(max_per_minute=10))
    assert limite.reservar() == 0.0


# --- The per-query cost: the one accounting ----------------------------------


def _contabilidad(uso):
    """The ledger port of `run`, over the real accounting of the product."""
    return lambda modelo, dinero: uso.contar_consulta("websearch", modelo, dinero)


def test_an_answered_query_is_counted_with_the_price_it_declares(monkeypatch):
    _falso(monkeypatch)
    uso = UsoV1()
    politica = WebsearchPolicy(provider="falso", cost_per_query=0.004)
    for _ in range(2):
        respuesta = run(
            "algo", politica, ask=lambda c, k: [], ledger=_contabilidad(uso)
        )
        assert respuesta.counted is True
        assert respuesta.cost == pytest.approx(0.004)
    resumen = uso.resumen()["websearch"]
    assert resumen["llamadas"] == 2
    assert resumen["ultimo_modelo"] == "falso"
    assert resumen["dinero"] == pytest.approx(0.008)
    assert resumen["llamadas_con_precio"] == 2
    assert uso.totales()["dinero"] == pytest.approx(0.008)
    assert uso.llamadas()[0]["dinero"] == pytest.approx(0.004)


def test_a_query_without_a_declared_price_is_counted_without_money(monkeypatch):
    _falso(monkeypatch)
    uso = UsoV1()
    run(
        "algo",
        WebsearchPolicy(provider="falso"),
        ask=lambda c, k: [],
        ledger=_contabilidad(uso),
    )
    resumen = uso.resumen()["websearch"]
    assert resumen["llamadas"] == 1
    assert resumen["dinero"] is None
    assert resumen["llamadas_con_precio"] == 0
    assert uso.totales()["llamadas"] == 1


def test_a_search_the_limiter_cut_is_not_in_the_accounting(monkeypatch):
    _falso(monkeypatch)
    uso = UsoV1()
    limite = _cupo(1)
    run(
        "a",
        WebsearchPolicy(provider="falso"),
        ask=lambda c, k: [],
        limiter=limite,
        ledger=_contabilidad(uso),
    )
    with pytest.raises(HTTPException):
        run(
            "b",
            WebsearchPolicy(provider="falso"),
            ask=lambda c, k: [],
            limiter=limite,
            ledger=_contabilidad(uso),
        )
    assert uso.resumen()["websearch"]["llamadas"] == 1


# --- The destination rule the web tool already applies (P-117) ----------------


def test_a_provider_on_a_local_address_is_not_called(monkeypatch):
    local = SearchProvider(
        name="local",
        label="Local",
        endpoint="http://127.0.0.1:9/buscar",
        secret_name="CLAVE_LOCAL",
    )
    monkeypatch.setitem(PROVIDERS, local.name, local)
    preguntas: list[str] = []
    with pytest.raises(SearchBlocked, match="loopback"):
        run(
            "algo",
            WebsearchPolicy(provider="local"),
            ask=lambda c, k: preguntas.append(c) or [],
        )
    assert preguntas == []


def test_a_provider_on_the_cloud_metadata_address_is_not_called(monkeypatch):
    """The same rule `webfetch` applies, so a search and a page read agree."""
    monkeypatch.setitem(
        PROVIDERS,
        "metadatos",
        SearchProvider(
            name="metadatos",
            label="Metadatos",
            endpoint="http://169.254.169.254/buscar",
            secret_name="CLAVE_META",
        ),
    )
    assert destinos.motivo_de_bloqueo_web("http://169.254.169.254/buscar")
    with pytest.raises(SearchBlocked):
        run("algo", WebsearchPolicy(provider="metadatos"), ask=lambda c, k: [])


# --- The gate: `websearch.use` is one more action ----------------------------


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


def _decision(consulta="algo", **kwargs):
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=_contexto(**kwargs),
        recurso=(ACTION, consulta),
    )


@pytest.mark.parametrize("permiso", ("preguntar", "automatico", "bypass"))
def test_a_deny_rule_denies_the_search_in_every_mode(permiso):
    decision = _decision(reglas=(Regla(ACTION, "*", "deny"),), permiso=permiso)
    assert decision.accion is Accion.DENEGAR


def test_an_allow_rule_dispenses_the_confirmation_of_the_default_mode():
    reglas = (Regla(ACTION, "*", "allow"),)
    assert _decision(reglas=reglas).accion is Accion.PERMITIR


def test_without_a_rule_the_mode_decides():
    assert _decision().accion is Accion.CONFIRMAR
    assert _decision(permiso="automatico").accion is Accion.PERMITIR
    assert _decision(permiso="bypass").accion is Accion.PERMITIR


def test_a_denied_search_never_leaves(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "permisos.toml").write_text(
        f'[[reglas]]\nherramienta = "{ACTION}"\npatron = "*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    preguntas: list[str] = []
    estado = _Estado(monkeypatch, preguntas, politica=True)
    with pytest.raises(HTTPException) as denegado:
        websearch_route.buscar("algo", estado)
    assert denegado.value.status_code == 403
    assert _cuerpo(denegado.value)["error"] == "busqueda_denegada"
    assert preguntas == []


def test_what_the_mode_would_ask_for_is_asked_in_the_one_tray(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    bandeja = gate_ejecucion.Confirmaciones(reloj=Reloj())
    monkeypatch.setattr(gate_ejecucion, "CONFIRMACIONES", bandeja)
    preguntas: list[str] = []
    estado = _Estado(monkeypatch, preguntas, politica=True)
    with pytest.raises(HTTPException) as pedida:
        websearch_route.buscar("algo", estado)
    detalle = _cuerpo(pedida.value)
    assert pedida.value.status_code == 409
    assert detalle["error"] == "requiere_confirmacion"
    assert detalle["origen"] == websearch_route.ORIGEN_BUSQUEDA
    assert detalle["operacion"] == websearch_route.ACCION_DE_BUSQUEDA
    assert bandeja.aprobar(detalle["confirmacion"]) is True
    # The same query, once confirmed, is answered: the approval is spent once.
    websearch_route.buscar("algo", estado)
    assert preguntas == ["algo"]
    assert estado.uso_v1.resumen()["websearch"]["llamadas"] == 1
    # And the search went through the limiter of the application, one query.
    assert estado.uso_v1.totales()["llamadas"] == 1


def _cuerpo(exc: HTTPException) -> dict:
    """The dict body a refusal of the gate carries: `detail` is typed as text
    upstream, and the gate answers with the object the tray shows."""
    return cast(dict, exc.detail)


def test_the_route_body_over_the_state_a_real_app_mounts(tmp_path, monkeypatch):
    """The limiter and the accounting a real server has, driven by the route body.

    What is left for the route itself is the call: this is the body it makes,
    with the limiter `register_mag_api` creates and the accounting `create_app`
    mounts, so the re-aiming and the counting are proved on the real objects and
    not on a stand-in.
    """
    from multiagentg.infrastructure.agent_server.agent_server import create_app

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    # `bypass` is the mode that lets a search through the gate without asking:
    # the default `preguntar` asks for every one, as it does for `webfetch`.
    (tmp_path / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    app = create_app(auth_token="t")
    preguntas: list[str] = []
    estado = _Estado(monkeypatch, preguntas, politica=True)
    estado.limite_investigar = app.state.limite_investigar
    estado.uso_v1 = app.state.uso_v1
    monkeypatch.setattr(
        websearch_route,
        "politica_de_busqueda",
        lambda cwd=None: WebsearchPolicy(provider=FAKE.name, cost_per_query=0.002),
    )
    respuesta = websearch_route.buscar("una consulta", estado)
    assert respuesta.counted is True
    assert respuesta.payload()["coste"] == 0.002
    assert app.state.uso_v1.resumen()["websearch"]["llamadas"] == 1
    assert app.state.uso_v1.totales()["dinero"] == 0.002
    assert preguntas == ["una consulta"]


class _Estado:
    """The application state the route has, with the fake provider behind it.

    `politica=True` makes the policy in force the one that names the fake
    provider: the reader of `prefs.toml` is replaced because no state folder in
    this environment declares a search provider (and none should: there is no
    key here), and the client of the provider is the test's, which records what
    it was asked instead of going out to the network.
    """

    def __init__(self, monkeypatch, preguntas, politica=False):
        _falso(monkeypatch)
        if politica:
            monkeypatch.setattr(
                websearch_route,
                "politica_de_busqueda",
                lambda cwd=None: WebsearchPolicy(provider=FAKE.name),
            )
        monkeypatch.setattr(
            providers,
            "ask_of",
            lambda proveedor: lambda consulta, clave: preguntas.append(consulta) or [],
        )
        self.limite_investigar = LimiteFrecuencia(10, reloj=Reloj())
        self.uso_v1 = UsoV1()
