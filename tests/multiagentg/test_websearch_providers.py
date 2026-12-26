"""The direct search provider clients: requests, answers and bounded errors (N-22).

Four providers besides Tavily are spoken to over standard-library HTTP, and
each has its own protocol: what it is asked, how it answers and which of its
fields is a title, a URL or a summary. What is checked here, one provider at a
time:

- **the request**: exact method, address, named headers and decoded body (or
  parsed query for the one GET), with no additional members and no key in the
  address or the body;
- **the key**: absent means exactly the empty string and is never stripped, so
  a whitespace-only key is a key and only the provider whose key is optional
  may be asked without one;
- **the normalization**: the exact field matrix of each provider, in array
  order, with the first `max_results` VALID items kept, malformed entries
  skipped and never stringified into a fake result;
- **the transport**: no environment proxies, no redirects, one wall deadline,
  an incremental 2 MiB cap, strict UTF-8 JSON and the fixed sanitized errors
  with no secret, body or exception text in them.

Every transport here is fake: no provider socket is opened, and the module's
opener is the seam the tests replace.
"""

import io
import json
import logging
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from email.message import Message
from typing import Any, cast

import pytest

from multiagentg.domain.websearch import SearchProvider
from multiagentg.infrastructure.brain_health import sonda
from multiagentg.infrastructure.web import providers_http
from tests.multiagentg.plazos import RETENCION_S

EXA = SearchProvider(
    name="exa",
    label="Exa",
    endpoint="https://api.exa.ai/search",
    secret_name="EXA_API_KEY",
)
FIRECRAWL = SearchProvider(
    name="firecrawl",
    label="Firecrawl",
    endpoint="https://api.firecrawl.dev/v2/search",
    secret_name="FIRECRAWL_API_KEY",
)
PARALLEL = SearchProvider(
    name="parallel",
    label="Parallel",
    endpoint="https://api.parallel.ai/v1/search",
    secret_name="PARALLEL_API_KEY",
)
TINYFISH = SearchProvider(
    name="tinyfish",
    label="TinyFish",
    endpoint="https://api.search.tinyfish.ai",
    secret_name="TINYFISH_API_KEY",
)

#: The four providers of this revision, by the name each client answers to.
PROVEEDORES = {
    "exa": EXA,
    "firecrawl": FIRECRAWL,
    "parallel": PARALLEL,
    "tinyfish": TINYFISH,
}

#: What each provider answers with a body the matrix accepts (the shapes are
#: per provider; the normalization tests pin them field by field).
RESPUESTAS = {
    "exa": {"results": []},
    "firecrawl": {"success": True, "data": {"web": []}},
    "parallel": {"results": []},
    "tinyfish": {"results": []},
}


def cliente(nombre: str):
    """The client of a provider, looked up when the test runs.

    A module that does not exist yet fails the test it is written for, not the
    import of the whole file.
    """
    return getattr(providers_http, nombre)


class Respuesta:
    """A provider response as the transport hands it over: status, headers, body."""

    def __init__(self, cuerpo, status=200, headers=None):
        if isinstance(cuerpo, bytes):
            self._cuerpo = cuerpo
        elif isinstance(cuerpo, str):
            self._cuerpo = cuerpo.encode("utf-8")
        else:
            self._cuerpo = json.dumps(cuerpo).encode("utf-8")
        self.status = status
        self.headers = dict(headers or {})
        self.leidos = 0

    def read1(self, n: int) -> bytes:
        trozo, self._cuerpo = self._cuerpo[:n], self._cuerpo[n:]
        self.leidos += len(trozo)
        return trozo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Transporte:
    """The fake opener: records every prepared request, answers or raises."""

    def __init__(self, respuesta):
        self.respuesta = respuesta
        self.pedidos: list[urllib.request.Request] = []
        self.plazos: list = []

    def __call__(self, pedido, plazo):
        self.pedidos.append(pedido)
        self.plazos.append(plazo)
        if isinstance(self.respuesta, BaseException):
            raise self.respuesta
        return self.respuesta

    @property
    def pedido(self) -> urllib.request.Request:
        assert self.pedidos, "no request was opened"
        return self.pedidos[-1]


@pytest.fixture
def transporte(monkeypatch):
    """A fake transport that answers what the test sets on `.respuesta`."""

    def registrar(nombre: str, respuesta=None) -> Transporte:
        falso = Transporte(
            respuesta if respuesta is not None else Respuesta(RESPUESTAS[nombre])
        )
        monkeypatch.setattr(providers_http, "_open", falso)
        return falso

    return registrar


def cabeceras(pedido: urllib.request.Request) -> dict[str, str]:
    """The named headers, lowercased: transport-generated ones do not exist here."""
    return {nombre.lower(): valor for nombre, valor in pedido.headers.items()}


def cuerpo(pedido: urllib.request.Request) -> dict:
    datos = pedido.data
    assert isinstance(datos, bytes), "this request carries no body"
    return json.loads(datos.decode("utf-8"))


def cabeceras_de(valores: dict[str, str] | None = None) -> Message:
    """The header mapping an HTTPError carries, as urllib types it."""
    mensaje = Message()
    for nombre, valor in (valores or {}).items():
        mensaje[nombre] = valor
    return mensaje


# --- R1: the key, exactly as written -----------------------------------------


def test_a_missing_key_fails_before_any_request(transporte):
    for nombre in ("exa", "firecrawl", "parallel"):
        falso = transporte(nombre)
        proveedor = PROVEEDORES[nombre]
        with pytest.raises(providers_http.ProviderSearchError) as falta:
            cliente(nombre)(proveedor, "una consulta", "")
        assert str(falta.value) == (
            f"{proveedor.label}: {proveedor.secret_name} is not configured"
        )
        assert falso.pedidos == [], nombre


def test_only_tinyfish_is_asked_without_a_key(transporte):
    falso = transporte("tinyfish")
    assert cliente("tinyfish")(TINYFISH, "una consulta", "") == []
    assert len(falso.pedidos) == 1
    assert "x-api-key" not in cabeceras(falso.pedido)


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel", "tinyfish"])
@pytest.mark.parametrize("clave", [" ", "  clave con espacios  "])
def test_a_whitespace_key_is_a_key_and_travels_unchanged(transporte, nombre, clave):
    falso = transporte(nombre)
    cliente(nombre)(PROVEEDORES[nombre], "una consulta", clave)
    assert len(falso.pedidos) == 1
    enviada = {
        "exa": cabeceras(falso.pedido).get("x-api-key"),
        "firecrawl": cabeceras(falso.pedido).get("authorization"),
        "parallel": cabeceras(falso.pedido).get("x-api-key"),
        "tinyfish": cabeceras(falso.pedido).get("x-api-key"),
    }[nombre]
    esperada = f"Bearer {clave}" if nombre == "firecrawl" else clave
    assert enviada == esperada


# --- R2: the exact request each provider receives ----------------------------


def test_exa_posts_its_exact_body(transporte):
    falso = transporte("exa")
    cliente("exa")(EXA, "una consulta", "clave-exa")
    pedido = falso.pedido
    assert pedido.get_method() == "POST"
    assert pedido.full_url == "https://api.exa.ai/search"
    assert cabeceras(pedido) == {
        "x-api-key": "clave-exa",
        "content-type": "application/json",
    }
    assert cuerpo(pedido) == {
        "query": "una consulta",
        "type": "auto",
        "numResults": EXA.max_results,
        "contents": {"highlights": True},
    }


def test_firecrawl_posts_its_exact_body(transporte):
    falso = transporte("firecrawl")
    cliente("firecrawl")(FIRECRAWL, "una consulta", "clave-fc")
    pedido = falso.pedido
    assert pedido.get_method() == "POST"
    assert pedido.full_url == "https://api.firecrawl.dev/v2/search"
    assert cabeceras(pedido) == {
        "authorization": "Bearer clave-fc",
        "content-type": "application/json",
    }
    assert cuerpo(pedido) == {"query": "una consulta", "limit": FIRECRAWL.max_results}


def test_parallel_posts_its_exact_body(transporte):
    falso = transporte("parallel")
    cliente("parallel")(PARALLEL, "una consulta", "clave-par")
    pedido = falso.pedido
    assert pedido.get_method() == "POST"
    assert pedido.full_url == "https://api.parallel.ai/v1/search"
    assert cabeceras(pedido) == {
        "x-api-key": "clave-par",
        "content-type": "application/json",
    }
    assert cuerpo(pedido) == {
        "objective": "una consulta",
        "search_queries": ["una consulta"],
        "advanced_settings": {"max_results": PARALLEL.max_results},
    }


def test_tinyfish_gets_its_exact_query_without_a_content_type(transporte):
    falso = transporte("tinyfish")
    cliente("tinyfish")(TINYFISH, "una consulta", "clave-tf")
    pedido = falso.pedido
    assert pedido.get_method() == "GET"
    partes = urllib.parse.urlsplit(pedido.full_url)
    assert (partes.scheme, partes.netloc, partes.path) == (
        "https",
        "api.search.tinyfish.ai",
        "",
    )
    assert urllib.parse.parse_qsl(partes.query, keep_blank_values=True) == [
        ("query", "una consulta"),
        ("location", "US"),
        ("language", "en"),
    ]
    assert pedido.data is None
    assert cabeceras(pedido) == {"x-api-key": "clave-tf"}


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel", "tinyfish"])
def test_a_unicode_query_round_trips(transporte, nombre):
    falso = transporte(nombre)
    consulta = "búsqueda ñ 漢字 € «comillas»"
    cliente(nombre)(PROVEEDORES[nombre], consulta, "clave")
    pedido = falso.pedido
    if nombre == "tinyfish":
        partes = urllib.parse.urlsplit(pedido.full_url)
        assert urllib.parse.parse_qs(partes.query)["query"] == [consulta]
    else:
        enviado = cuerpo(pedido)
        if nombre == "parallel":
            assert enviado["objective"] == consulta
            assert enviado["search_queries"] == [consulta]
        else:
            assert enviado["query"] == consulta


def test_the_key_never_appears_in_the_url_or_the_body(transporte):
    clave = "clave-secreta-sentinel"
    for nombre in PROVEEDORES:
        falso = transporte(nombre)
        cliente(nombre)(PROVEEDORES[nombre], "consulta", clave)
        pedido = falso.pedido
        assert clave not in pedido.full_url, nombre
        if pedido.data:
            assert clave not in pedido.data.decode("utf-8"), nombre


@pytest.mark.parametrize("nombre", ["exa", "firecrawl", "parallel"])
def test_the_provider_cap_travels_in_the_request(transporte, nombre):
    recortado = SearchProvider(
        name=PROVEEDORES[nombre].name,
        label=PROVEEDORES[nombre].label,
        endpoint=PROVEEDORES[nombre].endpoint,
        secret_name=PROVEEDORES[nombre].secret_name,
        max_results=2,
    )
    falso = transporte(nombre)
    cliente(nombre)(recortado, "q", "k")
    enviado = cuerpo(falso.pedido)
    enviado = {
        "exa": lambda d: d["numResults"],
        "firecrawl": lambda d: d["limit"],
        "parallel": lambda d: d["advanced_settings"]["max_results"],
    }[nombre](enviado)
    assert enviado == 2


def test_firecrawl_refuses_a_query_over_500_characters_before_the_request(transporte):
    falso = transporte("firecrawl")
    assert cliente("firecrawl")(FIRECRAWL, "x" * 500, "clave") == []
    assert len(falso.pedidos) == 1
    with pytest.raises(providers_http.ProviderSearchError) as larga:
        cliente("firecrawl")(FIRECRAWL, "x" * 501, "clave")
    assert str(larga.value) == "Firecrawl: query exceeds 500 characters"
    assert len(falso.pedidos) == 1


def test_tinyfish_refuses_a_query_over_2000_characters_before_the_request(transporte):
    falso = transporte("tinyfish")
    assert cliente("tinyfish")(TINYFISH, "x" * 2000, "") == []
    assert len(falso.pedidos) == 1
    with pytest.raises(providers_http.ProviderSearchError) as larga:
        cliente("tinyfish")(TINYFISH, "x" * 2001, "")
    assert str(larga.value) == "TinyFish: query exceeds 2000 characters"
    assert len(falso.pedidos) == 1


# --- R3: the exact normalization matrix of each provider ----------------------

URL = "https://ejemplo.test/pagina"


EXA_ITEMS = [
    pytest.param(
        {"title": "T", "url": URL, "highlights": ["uno", "dos"]},
        [{"titulo": "T", "url": URL, "resumen": "uno\ndos"}],
        id="normal",
    ),
    pytest.param(
        {"title": "T", "url": URL},
        [{"titulo": "T", "url": URL, "resumen": ""}],
        id="highlights-missing-means-empty",
    ),
    pytest.param(
        {"title": "T", "url": URL, "highlights": []},
        [{"titulo": "T", "url": URL, "resumen": ""}],
        id="highlights-empty-list",
    ),
    pytest.param(
        {"title": "T", "url": URL, "highlights": None}, [], id="highlights-null"
    ),
    pytest.param(
        {"title": "T", "url": URL, "highlights": "texto"}, [], id="highlights-not-list"
    ),
    pytest.param(
        {"title": "T", "url": URL, "highlights": ["a", 2]}, [], id="highlight-not-str"
    ),
    pytest.param({"url": URL}, [], id="title-missing"),
    pytest.param({"title": None, "url": URL}, [], id="title-null"),
    pytest.param({"title": 7, "url": URL}, [], id="title-not-str"),
    pytest.param({"title": "T"}, [], id="url-missing"),
    pytest.param({"title": "T", "url": "   "}, [], id="url-whitespace"),
    pytest.param({"title": "T", "url": 9}, [], id="url-not-str"),
    pytest.param(
        {"title": "T", "url": " https://ejemplo.test/ "},
        [{"titulo": "T", "url": " https://ejemplo.test/ ", "resumen": ""}],
        id="url-returned-unchanged",
    ),
]

FIRECRAWL_ITEMS = [
    pytest.param(
        {"title": "T", "description": "D", "url": URL},
        [{"titulo": "T", "url": URL, "resumen": "D"}],
        id="normal",
    ),
    pytest.param(
        {"url": URL}, [{"titulo": "", "url": URL, "resumen": ""}], id="text-missing"
    ),
    pytest.param({"title": None, "description": "D", "url": URL}, [], id="title-null"),
    pytest.param({"title": 7, "description": "D", "url": URL}, [], id="title-not-str"),
    pytest.param(
        {"title": "T", "description": None, "url": URL}, [], id="description-null"
    ),
    pytest.param(
        {"title": "T", "description": ["D"], "url": URL}, [], id="description-not-str"
    ),
    pytest.param({"title": "T", "description": "D"}, [], id="url-missing"),
    pytest.param(
        {"title": "T", "description": "D", "url": "  "}, [], id="url-whitespace"
    ),
]

PARALLEL_ITEMS = [
    pytest.param(
        {"title": "T", "url": URL, "excerpts": ["uno", "dos"]},
        [{"titulo": "T", "url": URL, "resumen": "uno\ndos"}],
        id="normal",
    ),
    pytest.param(
        {"url": URL, "excerpts": ["uno"]},
        [{"titulo": "", "url": URL, "resumen": "uno"}],
        id="title-missing-empty",
    ),
    pytest.param(
        {"title": None, "url": URL, "excerpts": []},
        [{"titulo": "", "url": URL, "resumen": ""}],
        id="title-null-empty",
    ),
    pytest.param({"title": 7, "url": URL, "excerpts": []}, [], id="title-not-str"),
    pytest.param({"title": "T", "url": URL}, [], id="excerpts-missing"),
    pytest.param({"title": "T", "url": URL, "excerpts": None}, [], id="excerpts-null"),
    pytest.param(
        {"title": "T", "url": URL, "excerpts": "uno"}, [], id="excerpts-not-list"
    ),
    pytest.param(
        {"title": "T", "url": URL, "excerpts": ["uno", 2]},
        [],
        id="excerpt-not-str",
    ),
    pytest.param({"title": "T", "excerpts": []}, [], id="url-missing"),
    pytest.param({"title": "T", "url": " ", "excerpts": []}, [], id="url-whitespace"),
]

TINYFISH_ITEMS = [
    pytest.param(
        {"title": "T", "snippet": "S", "url": URL},
        [{"titulo": "T", "url": URL, "resumen": "S"}],
        id="normal",
    ),
    pytest.param({"snippet": "S", "url": URL}, [], id="title-missing"),
    pytest.param({"title": None, "snippet": "S", "url": URL}, [], id="title-null"),
    pytest.param({"title": 7, "snippet": "S", "url": URL}, [], id="title-not-str"),
    pytest.param({"title": "T", "url": URL}, [], id="snippet-missing"),
    pytest.param({"title": "T", "snippet": None, "url": URL}, [], id="snippet-null"),
    pytest.param({"title": "T", "snippet": 7, "url": URL}, [], id="snippet-not-str"),
    pytest.param({"title": "T", "snippet": "S"}, [], id="url-missing"),
    pytest.param({"title": "T", "snippet": "S", "url": " "}, [], id="url-whitespace"),
]


def _cuerpo_con(nombre: str, items: list) -> dict:
    """The provider's answer around a list of raw items."""
    if nombre == "firecrawl":
        return {"success": True, "data": {"web": items}}
    return {"results": items}


@pytest.mark.parametrize(("item", "esperado"), EXA_ITEMS)
def test_exa_normalizes_each_item(transporte, item, esperado):
    transporte("exa", Respuesta(_cuerpo_con("exa", [item])))
    assert cliente("exa")(EXA, "q", "k") == esperado


@pytest.mark.parametrize(("item", "esperado"), FIRECRAWL_ITEMS)
def test_firecrawl_normalizes_each_item(transporte, item, esperado):
    transporte("firecrawl", Respuesta(_cuerpo_con("firecrawl", [item])))
    assert cliente("firecrawl")(FIRECRAWL, "q", "k") == esperado


@pytest.mark.parametrize(("item", "esperado"), PARALLEL_ITEMS)
def test_parallel_normalizes_each_item(transporte, item, esperado):
    transporte("parallel", Respuesta(_cuerpo_con("parallel", [item])))
    assert cliente("parallel")(PARALLEL, "q", "k") == esperado


@pytest.mark.parametrize(("item", "esperado"), TINYFISH_ITEMS)
def test_tinyfish_normalizes_each_item(transporte, item, esperado):
    transporte("tinyfish", Respuesta(_cuerpo_con("tinyfish", [item])))
    assert cliente("tinyfish")(TINYFISH, "q", "k") == esperado


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_an_empty_array_is_a_valid_empty_answer(transporte, nombre):
    transporte(nombre, Respuesta(_cuerpo_con(nombre, [])))
    assert cliente(nombre)(PROVEEDORES[nombre], "q", "k") == []


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_non_dictionary_items_are_skipped(transporte, nombre):
    crudos = [
        "texto",
        None,
        7,
        [],
        {
            "title": "T",
            "url": URL,
            "snippet": "S",
            "highlights": ["a"],
            "excerpts": ["a"],
            "description": "D",
        },
    ]
    transporte(nombre, Respuesta(_cuerpo_con(nombre, crudos)))
    resultado = cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert len(resultado) == 1
    assert resultado[0]["url"] == URL


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_a_malformed_item_does_not_consume_the_cap(transporte, nombre):
    proveedor = SearchProvider(
        name=PROVEEDORES[nombre].name,
        label=PROVEEDORES[nombre].label,
        endpoint=PROVEEDORES[nombre].endpoint,
        secret_name=PROVEEDORES[nombre].secret_name,
        max_results=1,
    )
    items = [
        {"title": 7, "url": URL},
        {
            "title": "T",
            "url": URL,
            "snippet": "S",
            "highlights": ["a"],
            "excerpts": ["a"],
            "description": "D",
        },
        {
            "title": "U",
            "url": URL + "/2",
            "snippet": "S",
            "highlights": ["b"],
            "excerpts": ["b"],
            "description": "D",
        },
    ]
    transporte(nombre, Respuesta(_cuerpo_con(nombre, items)))
    resultado = cliente(nombre)(proveedor, "q", "k")
    assert [r["url"] for r in resultado] == [URL]


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_the_cap_keeps_the_first_valid_items_in_order(transporte, nombre):
    proveedor = SearchProvider(
        name=PROVEEDORES[nombre].name,
        label=PROVEEDORES[nombre].label,
        endpoint=PROVEEDORES[nombre].endpoint,
        secret_name=PROVEEDORES[nombre].secret_name,
        max_results=2,
    )
    items = [
        {
            "title": str(n),
            "url": f"{URL}/{n}",
            "snippet": "S",
            "highlights": ["a"],
            "excerpts": ["a"],
            "description": "D",
        }
        for n in range(4)
    ]
    transporte(nombre, Respuesta(_cuerpo_con(nombre, items)))
    resultado = cliente(nombre)(proveedor, "q", "k")
    assert [r["url"] for r in resultado] == [f"{URL}/0", f"{URL}/1"]


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_a_summary_is_cut_at_500_characters(transporte, nombre):
    largo = "ñ" * 501
    item = {
        "title": "T",
        "url": URL,
        "snippet": largo,
        "highlights": [largo],
        "excerpts": [largo],
        "description": largo,
    }
    transporte(nombre, Respuesta(_cuerpo_con(nombre, [item])))
    resultado = cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert len(resultado[0]["resumen"]) == 500
    assert resultado[0]["resumen"] == "ñ" * 500


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_a_non_ascii_answer_is_kept_as_it_came(transporte, nombre):
    item = {
        "title": "ñandú 漢字",
        "url": "https://ejemplo.test/ñ",
        "snippet": "resumen ñ",
        "highlights": ["resumen ñ"],
        "excerpts": ["resumen ñ"],
        "description": "resumen ñ",
    }
    transporte(nombre, Respuesta(_cuerpo_con(nombre, [item])))
    resultado = cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert resultado[0]["titulo"] == "ñandú 漢字"
    assert resultado[0]["url"] == "https://ejemplo.test/ñ"
    assert resultado[0]["resumen"] == "resumen ñ"


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
@pytest.mark.parametrize("datos", [[], "texto", 7, None])
def test_a_non_object_top_level_answer_is_an_invalid_response(
    transporte, nombre, datos
):
    transporte(nombre, Respuesta(json.dumps(datos)))
    with pytest.raises(providers_http.ProviderSearchError) as mala:
        cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert str(mala.value) == f"{PROVEEDORES[nombre].label}: invalid response"


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
@pytest.mark.parametrize("arreglo", [None, "texto", 7, {}])
def test_a_wrong_result_array_is_an_invalid_response(transporte, nombre, arreglo):
    if nombre == "firecrawl":
        datos = {"success": True, "data": {"web": arreglo}}
    else:
        datos = {"results": arreglo}
    transporte(nombre, Respuesta(datos))
    with pytest.raises(providers_http.ProviderSearchError) as mala:
        cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert str(mala.value) == f"{PROVEEDORES[nombre].label}: invalid response"


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_a_missing_result_array_is_an_invalid_response(transporte, nombre):
    datos = {"success": True} if nombre == "firecrawl" else {}
    transporte(nombre, Respuesta(datos))
    with pytest.raises(providers_http.ProviderSearchError) as mala:
        cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert str(mala.value) == f"{PROVEEDORES[nombre].label}: invalid response"


@pytest.mark.parametrize(
    "datos",
    [
        {"success": False, "data": {"web": []}},
        {"data": {"web": []}},
        {"success": True},
        {"success": 1, "data": {"web": []}},
        {"success": "true", "data": {"web": []}},
    ],
)
def test_firecrawl_without_success_true_is_an_invalid_response(transporte, datos):
    transporte("firecrawl", Respuesta(datos))
    with pytest.raises(providers_http.ProviderSearchError) as mala:
        cliente("firecrawl")(FIRECRAWL, "q", "k")
    assert str(mala.value) == "Firecrawl: invalid response"


# --- R4: statuses, the bounded transport and the fixed errors ----------------


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
@pytest.mark.parametrize("estado", [200, 201])
def test_a_2xx_with_a_valid_body_is_an_answer(transporte, nombre, estado):
    transporte(nombre, Respuesta(_cuerpo_con(nombre, []), status=estado))
    if nombre == "firecrawl" and estado != 200:
        with pytest.raises(providers_http.ProviderSearchError) as error:
            cliente(nombre)(PROVEEDORES[nombre], "q", "k")
        assert str(error.value) == f"Firecrawl: HTTP {estado}"
    else:
        assert cliente(nombre)(PROVEEDORES[nombre], "q", "k") == []


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_an_empty_204_follows_each_provider_rule(transporte, nombre):
    transporte(nombre, Respuesta(b"", status=204))
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    if nombre == "firecrawl":
        assert str(error.value) == "Firecrawl: HTTP 204"
    else:
        assert str(error.value) == f"{PROVEEDORES[nombre].label}: invalid response"


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
@pytest.mark.parametrize("estado", [400, 401, 402, 403, 404, 408, 429, 500, 503])
def test_an_http_error_is_the_fixed_form(transporte, nombre, estado):
    proveedor = PROVEEDORES[nombre]
    transporte(
        nombre,
        urllib.error.HTTPError(
            proveedor.endpoint, estado, "Error", cabeceras_de(), io.BytesIO(b"cuerpo")
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente(nombre)(proveedor, "q", "k")
    assert str(error.value) == f"{proveedor.label}: HTTP {estado}"
    assert len(str(error.value)) <= 256


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_an_http_error_response_is_closed(transporte, nombre):
    proveedor = PROVEEDORES[nombre]
    cuerpo = io.BytesIO(b"secreto")
    transporte(
        nombre,
        urllib.error.HTTPError(
            proveedor.endpoint, 500, "Error", cabeceras_de(), cuerpo
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError):
        cliente(nombre)(proveedor, "q", "k")
    assert cuerpo.closed


def test_a_redirect_status_is_an_http_error(transporte):
    transporte(
        "exa",
        urllib.error.HTTPError(
            EXA.endpoint,
            302,
            "Found",
            cabeceras_de({"Location": "https://malo.test/"}),
            io.BytesIO(b""),
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == "Exa: HTTP 302"


@pytest.mark.parametrize(
    ("valor", "incluido"),
    [
        pytest.param("120", True, id="digits"),
        pytest.param("0", True, id="one-digit"),
        pytest.param("1234567890", True, id="ten-digits"),
        pytest.param("12345678901", False, id="eleven-digits"),
        pytest.param("-1", False, id="negative"),
        pytest.param(" 120", False, id="leading-space"),
        pytest.param("Wed, 21 Oct 2015 07:28:00 GMT", True, id="http-date"),
        pytest.param("no es una fecha", False, id="not-a-date"),
        pytest.param("Wed, 21 Oct 2015 07:28:00 GMT\t", False, id="control"),
        pytest.param("Wed, 21 Oct 2015 07:28:00 GMT" + " " * 36, False, id="too-long"),
        pytest.param("ñ" * 5, False, id="not-ascii"),
        pytest.param("\uff11\uff12\uff13", False, id="not-ascii-digits"),
    ],
)
def test_retry_after_is_copied_only_when_it_is_standard(transporte, valor, incluido):
    transporte(
        "exa",
        urllib.error.HTTPError(
            EXA.endpoint,
            429,
            "Too Many",
            cabeceras_de({"Retry-After": valor}),
            io.BytesIO(b""),
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    if incluido:
        assert str(error.value) == f"Exa: HTTP 429\nRetry-After: {valor}"
    else:
        assert str(error.value) == "Exa: HTTP 429"
    assert len(str(error.value)) <= 256


@pytest.mark.parametrize(
    ("fallo", "mensaje"),
    [
        pytest.param(TimeoutError(), "Exa: request timed out", id="timeout"),
        pytest.param(
            urllib.error.URLError(TimeoutError()),
            "Exa: request timed out",
            id="url-error-timeout",
        ),
        pytest.param(
            ConnectionRefusedError("rechazada"), "Exa: network failure", id="refused"
        ),
        pytest.param(
            urllib.error.URLError(OSError("sin ruta")),
            "Exa: network failure",
            id="url-error",
        ),
        pytest.param(OSError("roto"), "Exa: network failure", id="os-error"),
    ],
)
def test_transport_failures_are_two_fixed_forms(transporte, fallo, mensaje):
    transporte("exa", fallo)
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == mensaje


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
@pytest.mark.parametrize(
    "cuerpo",
    [
        pytest.param(b'{"x": "\xff"}', id="invalid-utf8"),
        pytest.param(b"no es json", id="invalid-json"),
        pytest.param(b"", id="empty"),
    ],
)
def test_a_body_that_is_not_strict_utf8_json_is_invalid(transporte, nombre, cuerpo):
    transporte(nombre, Respuesta(cuerpo))
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert str(error.value) == f"{PROVEEDORES[nombre].label}: invalid response"


#: An otherwise valid answer of each provider whose only defect is one byte
#: that is not UTF-8: a lenient decode would turn it into a usable item.
INVALIDAS = {
    "exa": b'{"results": [{"title": "\xff", "url": "https://x/1", "highlights": []}]}',
    "firecrawl": (
        b'{"success": true, "data": {"web": [{"title": "\xff", "url": "https://x/1"}]}}'
    ),
    "parallel": (
        b'{"results": [{"title": "\xff", "url": "https://x/1", "excerpts": []}]}'
    ),
    "tinyfish": (
        b'{"results": [{"title": "\xff", "url": "https://x/1", "snippet": "s"}]}'
    ),
}


@pytest.mark.parametrize("nombre", list(PROVEEDORES))
def test_an_invalid_utf8_byte_inside_a_valid_shape_is_invalid(transporte, nombre):
    transporte(nombre, Respuesta(INVALIDAS[nombre]))
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente(nombre)(PROVEEDORES[nombre], "q", "k")
    assert str(error.value) == f"{PROVEEDORES[nombre].label}: invalid response"


def _cuerpo_exacto(extra: int = 0) -> bytes:
    """A valid Exa answer whose body is exactly the cap (plus `extra` bytes)."""
    prefijo, sufijo = b'{"results": [], "pad": "', b'"}'
    relleno = providers_http.MAX_BYTES - len(prefijo) - len(sufijo) + extra
    return prefijo + b"x" * relleno + sufijo


def test_the_exact_cap_is_accepted(transporte):
    cuerpo = _cuerpo_exacto()
    assert len(cuerpo) == providers_http.MAX_BYTES
    transporte("exa", Respuesta(cuerpo))
    assert cliente("exa")(EXA, "q", "k") == []


def test_one_byte_over_the_cap_is_rejected_without_truncating(transporte):
    falso = transporte("exa", Respuesta(_cuerpo_exacto(1)))
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == "Exa: response exceeds 2 MiB"
    assert falso.respuesta.leidos == providers_http.MAX_BYTES + 1


class PlazoFalso:
    """A deadline that spends one second per check: the wall is the checks."""

    def __init__(self, segundos: float):
        self.queda = segundos
        self.cortado = False

    def restante(self) -> float:
        return max(self.queda, 0.001)

    def comprobar(self) -> None:
        if self.queda <= 0:
            raise TimeoutError("tiempo agotado")
        self.queda -= 1

    def registrar(self, sock) -> None:
        pass

    def cortar(self) -> None:
        self.cortado = True


class Goteo(Respuesta):
    """A body that drips forever, one byte at a time."""

    def __init__(self, gotas: int = 100):
        super().__init__(b"")
        self.gotas = gotas

    def read1(self, n: int) -> bytes:
        if self.gotas <= 0:
            return b""
        self.gotas -= 1
        self.leidos += 1
        return b"x"


def test_the_deadline_is_thirty_monotonic_seconds():
    assert providers_http.DEADLINE_S == 30.0
    plazo = providers_http._deadline()
    assert isinstance(plazo, sonda._Plazo)
    assert 0 < plazo.restante() <= 30.0


def test_the_deadline_covers_a_slow_drip_body(transporte, monkeypatch):
    monkeypatch.setattr(providers_http, "_deadline", lambda: PlazoFalso(30))
    transporte("exa", Goteo())
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == "Exa: request timed out"


def test_the_opener_ignores_environment_proxies_and_follows_no_redirect(
    monkeypatch,
):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalido:8080")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalido:8080")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalido:8080")
    # A default opener does read the environment: the contrast below is real.
    con_proxy = urllib.request.build_opener(urllib.request.ProxyHandler())
    assert any(
        isinstance(h, urllib.request.ProxyHandler) and h.proxies
        for h in cast(Any, con_proxy).handlers
    )
    abridor = providers_http._opener(providers_http._deadline())
    assert not any(
        isinstance(h, urllib.request.ProxyHandler) and h.proxies
        for h in cast(Any, abridor).handlers
    )
    redirecciones = [
        h
        for h in cast(Any, abridor).handlers
        if isinstance(h, urllib.request.HTTPRedirectHandler)
    ]
    assert len(redirecciones) == 1
    pedido = urllib.request.Request(EXA.endpoint)
    assert (
        redirecciones[0].redirect_request(
            pedido, None, 302, "Found", {}, "https://malo.test/"
        )
        is None
    )


def test_no_secret_body_or_exception_text_escapes(transporte):
    secreto = "clave-sentinel-9f3"
    transporte(
        "exa",
        urllib.error.HTTPError(
            EXA.endpoint,
            500,
            secreto,
            cabeceras_de({"X-Secret": secreto, "Retry-After": secreto}),
            io.BytesIO(secreto.encode()),
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", secreto)
    texto = str(error.value)
    assert secreto not in texto
    assert "X-Secret" not in texto
    assert EXA.endpoint not in texto
    assert secreto not in "".join(traceback.format_exception(error.value))


def test_the_key_is_never_logged(transporte, caplog):
    secreto = "clave-sentinel-log"
    caplog.set_level(logging.DEBUG)
    transporte(
        "exa",
        urllib.error.HTTPError(
            EXA.endpoint, 500, "Error", cabeceras_de(), io.BytesIO(secreto.encode())
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError):
        cliente("exa")(EXA, "q", secreto)
    assert secreto not in caplog.text


# --- The audit: the deadline is a hard wall, and the exact limits ------------


class PlazoConAviso:
    """A deadline over the real clock whose cut unblocks the fake read."""

    def __init__(self, segundos: float):
        self.limite = time.monotonic() + segundos
        self.cortado = threading.Event()

    def restante(self) -> float:
        return self.limite - time.monotonic()

    def comprobar(self) -> None:
        if self.restante() <= 0:
            raise TimeoutError("tiempo agotado")

    def registrar(self, sock) -> None:
        pass

    def cortar(self) -> None:
        self.cortado.set()


class LecturaAtascada(Respuesta):
    """A body read that does not return until the deadline cuts it (or the retention ends)."""

    def __init__(self, aviso: threading.Event, donde: str):
        super().__init__(b"")
        self.aviso = aviso
        self.donde = donde

    def read1(self, n: int) -> bytes:
        self.aviso.wait(RETENCION_S)
        raise ConnectionError("socket cerrado")


@pytest.mark.parametrize("donde", ["cuerpo", "apertura"])
def test_the_deadline_is_a_hard_wall(transporte, monkeypatch, donde):
    """A read or a connection that stalls returns at the deadline, not at its own timeout."""
    plazo = PlazoConAviso(0.2)
    monkeypatch.setattr(providers_http, "_deadline", lambda: plazo)

    def abrir(pedido, plazo_recibido):
        if donde == "apertura":
            plazo.cortado.wait(RETENCION_S)
            raise ConnectionError("sin conexión")
        return LecturaAtascada(plazo.cortado, donde)

    monkeypatch.setattr(providers_http, "_open", abrir)
    inicio = time.monotonic()
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    transcurrido = time.monotonic() - inicio
    assert str(error.value) == "Exa: request timed out"
    assert transcurrido < RETENCION_S, transcurrido


def test_the_transport_limits_are_exact():
    assert providers_http.MAX_BYTES == 2 * 1024 * 1024
    assert providers_http.RETRY_AFTER_MAX == 64


def test_a_deeply_nested_answer_is_an_invalid_response(transporte):
    transporte("exa", Respuesta(b'{"x": ' + b"[" * 100000 + b"]" * 100000 + b"}"))
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == "Exa: invalid response"


def test_retry_after_is_copied_on_a_503_too(transporte):
    transporte(
        "exa",
        urllib.error.HTTPError(
            EXA.endpoint,
            503,
            "Unavailable",
            cabeceras_de({"Retry-After": "120"}),
            io.BytesIO(b""),
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == "Exa: HTTP 503\nRetry-After: 120"


@pytest.mark.parametrize("estado", [201, 204])
def test_firecrawl_keeps_retry_after_on_a_non_200_2xx(transporte, estado):
    """R4: every non-200 Firecrawl status is an HTTP error, with its Retry-After."""
    transporte(
        "firecrawl",
        Respuesta(
            {"success": True, "data": {"web": []}},
            status=estado,
            headers={"Retry-After": "45"},
        ),
    )
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("firecrawl")(FIRECRAWL, "q", "k")
    assert str(error.value) == f"Firecrawl: HTTP {estado}\nRetry-After: 45"


def test_an_unknown_transport_exception_is_the_fixed_network_form(transporte):
    """R4: an unmapped exception type never leaks; the fixed form answers."""
    centinela = "secreto-interno-no-reproducible"
    transporte("exa", RuntimeError(f"boom {centinela}"))
    with pytest.raises(providers_http.ProviderSearchError) as error:
        cliente("exa")(EXA, "q", "k")
    assert str(error.value) == "Exa: network failure"
    assert centinela not in str(error.value)
