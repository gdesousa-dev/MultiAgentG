"""Tokens and money on the `/v1` path (P-115, B-01 of the deep audit).

Before this, `/v1` answered without `usage`: the adapter threw away what the
provider had counted, the vendored conversation had nothing to accumulate per
conversation and neither a budget nor the compaction could be built on top of
it. Here the whole real path runs against a fake brain that reports usage --
endpoint, router, `LiteLLMTransport`, the accounting -- and only who answers
is fake: a server on a socket that speaks the OpenAI chat-completions API,
exactly like any compatible provider.

Two rules are checked as much as the numbers, because they are the point:

- what the provider did not report is absent, not zero and not summed: the
  client can tell "the provider said nothing" from "the provider said zero";
- money appears only where a profile declares a price. There is no price table
  in this repo and none is inferred from a model name, so a profile without one
  counts tokens and says it has no price.
"""

import json

import pytest
from fastapi.testclient import TestClient

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.domain.brain import BrainModel, BrainProfile, Price, price_of
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.uso_v1 import (
    UsoV1,
    dinero_de,
    tope_del_entorno,
)
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
_TURNO = {"messages": [{"role": "user", "content": "hola"}]}

#: What a provider that counts everything reports: the two plain fields, their
#: total, the prompt tokens served from cache, the ones written to cache and
#: the completion tokens a reasoning model spent thinking.
USO_COMPLETO = {
    "prompt_tokens": 1200,
    "completion_tokens": 300,
    "total_tokens": 1500,
    "prompt_tokens_details": {"cached_tokens": 800, "cache_creation_tokens": 100},
    "completion_tokens_details": {"reasoning_tokens": 120},
}


def _cliente(app):
    # TestClient pretends to be 127.0.0.1: without this `scope["client"]` is
    # "testclient" and our own auth (real loopback) answers 403 every time.
    return TestClient(app, client=("127.0.0.1", 50000))


def _toml(url: str, precio: str = "", extra: str = "") -> str:
    return (
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        f'base_url = "{url}"\nmodel = "m-local"\n'
        'band = "A"\napi_key_env = ""\n' + precio + extra
    )


def _un_perfil(tmp_path, monkeypatch, url: str, precio: str = "", extra: str = ""):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    (tmp_path / "brains.toml").write_text(_toml(url, precio, extra), encoding="utf-8")


def _chat(cliente, cuerpo=None):
    return cliente.post("/v1/chat/completions", headers=HEADERS, json=cuerpo or _TURNO)


def test_la_respuesta_lleva_el_uso_que_el_proveedor_conto(tmp_path, monkeypatch):
    """`/v1` answers the usage, field by field, as the provider wrote it."""
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO_COMPLETO))
    ) as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url)
        respuesta = _chat(_cliente(create_app(auth_token="t")))
        (chat,) = servidor.chats()
    assert respuesta.status_code == 200
    # The flat names, the ones the canvas and the accounting already read.
    assert respuesta.json()["usage"] == {
        "prompt_tokens": 1200,
        "completion_tokens": 300,
        "total_tokens": 1500,
        "cache_read_tokens": 800,
        "cache_write_tokens": 100,
        "reasoning_tokens": 120,
    }
    # And the provider was asked the same call as always: the usage travels in
    # the answer, it is not an extra request.
    assert "usage" not in chat.cuerpo


def test_lo_que_el_proveedor_no_dijo_no_se_inventa(tmp_path, monkeypatch):
    """A brain that counts only the plain fields leaves the rest absent."""
    uso = {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(uso))
    ) as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url)
        cliente = _cliente(create_app(auth_token="t"))
        respuesta = _chat(cliente)
        contabilidad = cliente.get("/api/uso/v1", headers=HEADERS).json()
    uso_publicado = respuesta.json()["usage"]
    assert uso_publicado == uso
    assert "cache_read_tokens" not in uso_publicado
    assert "reasoning_tokens" not in uso_publicado
    # The sum is not calculated either: 14 is what the provider said, not what
    # 10 + 4 would give.
    tokens = contabilidad["perfiles"]["local"]["tokens"]
    assert tokens == uso


def test_un_cerebro_que_no_cuenta_no_deja_uso(tmp_path, monkeypatch):
    """No usage at all: no `usage` in the answer, and the call is still counted."""
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso={})
    ) as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url)
        cliente = _cliente(create_app(auth_token="t"))
        respuesta = _chat(cliente)
        contabilidad = cliente.get("/api/uso/v1", headers=HEADERS).json()
    assert respuesta.status_code == 200
    assert "usage" not in respuesta.json()
    perfil = contabilidad["perfiles"]["local"]
    assert perfil["llamadas"] == 1
    assert perfil["tokens"] == {}
    assert perfil["dinero"] is None


def test_la_contabilidad_guarda_cada_llamada_y_el_total(tmp_path, monkeypatch):
    """Each call keeps its own tokens, and the total is the sum of what was counted."""
    uso = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(uso))
    ) as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url)
        cliente = _cliente(create_app(auth_token="t"))
        assert _chat(cliente).status_code == 200
        assert (
            _chat(
                cliente, {"messages": [{"role": "user", "content": "otra"}]}
            ).status_code
            == 200
        )
        contabilidad = cliente.get("/api/uso/v1", headers=HEADERS).json()
    tokens = [llamada["tokens"] for llamada in contabilidad["llamadas"]]
    assert tokens == [dict(uso), dict(uso)]
    assert contabilidad["totales"] == {
        "llamadas": 2,
        "tokens": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24},
        "dinero": None,
        "llamadas_con_precio": 0,
    }


def test_el_dinero_solo_aparece_con_precio_declarado(tmp_path, monkeypatch):
    """A profile that declares a price shows money; one that does not, does not."""
    precio = "[profiles.price]\ninput_per_million = 0.5\noutput_per_million = 1.0\n"
    otro_perfil = (
        '[[profiles]]\nname = "empobrecido"\nkind = "local"\n'
        'base_url = "{url}"\nmodel = "m-otro"\nband = "A"\napi_key_env = ""\n'
    )
    with ServidorFalso(
        responder=lambda prompt: Respuesta(
            texto="hola",
            uso={"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
        )
    ) as servidor:
        _un_perfil(
            tmp_path,
            monkeypatch,
            servidor.url,
            precio=precio,
            extra=otro_perfil.format(url=servidor.url),
        )
        cliente = _cliente(create_app(auth_token="t"))
        assert _chat(cliente).status_code == 200
        assert _chat(cliente, {"model": "empobrecido", **_TURNO}).status_code == 200
        contabilidad = cliente.get("/api/uso/v1", headers=HEADERS).json()
    con_precio = contabilidad["perfiles"]["local"]
    # 1000 input at 0.5 per million + 500 output at 1 per million = 0.001.
    assert con_precio["dinero"] == 0.001
    assert con_precio["llamadas_con_precio"] == 1
    sin_precio = contabilidad["perfiles"]["empobrecido"]
    assert sin_precio["dinero"] is None
    assert sin_precio["llamadas_con_precio"] == 0
    assert sin_precio["tokens"] == {
        "prompt_tokens": 1000,
        "completion_tokens": 500,
        "total_tokens": 1500,
    }
    # The total is only what has a price: it says so with the count.
    assert contabilidad["totales"]["dinero"] == 0.001
    assert contabilidad["totales"]["llamadas_con_precio"] == 1


def test_el_precio_es_del_modelo_no_del_perfil(tmp_path, monkeypatch):
    """In a profile with several models the price is each model's own."""
    modelos = (
        '[[profiles.models]]\nid = "m-local"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n'
        "[profiles.models.price]\ninput_per_million = 2.0\noutput_per_million = 4.0\n"
        '[[profiles.models]]\nid = "m-gratis"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n'
    )
    with ServidorFalso(
        responder=lambda prompt: Respuesta(
            texto="hola",
            uso={"prompt_tokens": 500_000, "completion_tokens": 250_000},
        )
    ) as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url, extra=modelos)
        cliente = _cliente(create_app(auth_token="t"))
        gratis = _chat(cliente, {"model": "openai/local/m-gratis", **_TURNO})
        caro = _chat(cliente, {"model": "openai/local/m-local", **_TURNO})
        contabilidad = cliente.get("/api/uso/v1", headers=HEADERS).json()
    assert gratis.status_code == caro.status_code == 200
    llamadas = contabilidad["llamadas"]
    assert llamadas[0]["modelo"] == "m-gratis"
    assert llamadas[0]["dinero"] is None
    assert llamadas[1]["modelo"] == "m-local"
    # 0.5M input at 2 per million = 1.0, and 0.25M output at 4 per million = 1.0.
    assert llamadas[1]["dinero"] == 2.0
    assert contabilidad["perfiles"]["local"]["dinero"] == 2.0


def test_un_precio_a_medias_es_un_error_de_configuracion(tmp_path, monkeypatch):
    """A price with only one half cannot multiply anything: it is not accepted."""
    precio = "[profiles.price]\ninput_per_million = 0.5\n"
    with ServidorFalso() as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url, precio=precio)
        respuesta = _chat(_cliente(create_app(auth_token="t")))
    assert respuesta.status_code == 500
    assert "price" in respuesta.text


def test_el_uso_viaja_en_un_chunk_final_sin_choices(tmp_path, monkeypatch):
    """Usage survives clients that rebuild streams from a final usage-only chunk."""
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO_COMPLETO))
    ) as servidor:
        _un_perfil(tmp_path, monkeypatch, servidor.url)
        respuesta = _chat(
            _cliente(create_app(auth_token="t")), {**_TURNO, "stream": True}
        )
    assert respuesta.status_code == 200
    lineas = [
        linea.removeprefix("data: ")
        for linea in respuesta.text.splitlines()
        if linea.startswith("data: ")
    ]
    assert len(lineas) == 3
    assert lineas[-1] == "[DONE]"
    contenido = json.loads(lineas[0])
    assert contenido["object"] == "chat.completion.chunk"
    assert contenido["choices"][0]["finish_reason"] == "stop"
    assert "usage" not in contenido
    trozo = json.loads(lineas[1])
    assert trozo["object"] == "chat.completion.chunk"
    assert trozo["choices"] == []
    assert trozo["usage"]["prompt_tokens"] == 1200
    assert trozo["usage"]["cache_read_tokens"] == 800


def _transporte(falso):
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )

    perfil = BrainProfile("l", "local", "http://127.0.0.1:1/v1", "m", "A", "")
    return LiteLLMTransport(complete_fn=falso).complete(perfil, [], None)


def test_el_transporte_lee_las_dos_formas_de_uso():
    """The adapter reads the chat-completions shape and the plain one."""
    from types import SimpleNamespace

    como_litellm = SimpleNamespace(
        choices=(),
        usage=SimpleNamespace(
            prompt_tokens=7,
            completion_tokens=3,
            total_tokens=10,
            prompt_tokens_details=SimpleNamespace(
                cached_tokens=5, cache_creation_tokens=1
            ),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=2),
        ),
    )
    uso = Usage(
        prompt_tokens=7,
        completion_tokens=3,
        total_tokens=10,
        cache_read_tokens=5,
        cache_write_tokens=1,
        reasoning_tokens=2,
    )

    def objeto(**kwargs):
        return como_litellm

    def plano(**kwargs):
        return {
            "choices": [],
            "usage": {
                "prompt_tokens": 7,
                "completion_tokens": 3,
                "total_tokens": 10,
                "cache_read_input_tokens": 5,
                "cache_creation_input_tokens": 1,
                "reasoning_tokens": 2,
            },
        }

    assert _transporte(objeto).usage == uso
    assert _transporte(plano).usage == uso


def test_el_transporte_sin_uso_no_inventa_uso():
    """A provider that says nothing gives no usage, and that is kept."""

    def falso(**kwargs):
        return {"choices": [{"message": {"content": "hola"}}]}

    respuesta = _transporte(falso)
    assert respuesta.usage is None
    assert [c.text for c in respuesta.chunks] == ["hola"]


def test_usage_solo_publica_lo_contado():
    assert Usage(prompt_tokens=3, completion_tokens=1).payload() == {
        "prompt_tokens": 3,
        "completion_tokens": 1,
    }
    assert Usage().payload() == {}


def test_dinero_de_no_inventa_lo_que_no_se_puede_saber():
    precio = Price(input_per_million=1.0, output_per_million=2.0)
    # Sin uso no hay dinero que calcular.
    assert dinero_de(None, precio) is None
    # Sin precio declarado no hay dinero que mostrar.
    assert dinero_de(Usage(prompt_tokens=10, completion_tokens=10), None) is None
    # Sin los tokens de entrada y salida, cualquier cifra seria inventada.
    assert dinero_de(Usage(prompt_tokens=10), precio) is None
    assert dinero_de(Usage(completion_tokens=10), precio) is None
    # Los tokens de cache van dentro de los de entrada: no se cobran aparte.
    assert (
        dinero_de(
            Usage(
                prompt_tokens=1_000_000,
                completion_tokens=500_000,
                cache_read_tokens=900_000,
            ),
            precio,
        )
        == 2.0
    )


def test_price_of_mira_el_modelo_y_su_perfil():
    perfil = BrainProfile(
        "p",
        "local",
        "http://127.0.0.1:1/v1",
        "m-a",
        "A",
        "",
        models=(
            BrainModel("m-a", True, "active", "manual", Price(1.0, 2.0)),
            BrainModel("m-b", True, "active", "manual"),
        ),
    )
    assert price_of(perfil, "m-a") == Price(1.0, 2.0)
    assert price_of(perfil, "m-b") is None
    assert price_of(perfil, "m-que-no-existe") is None
    # Un perfil de un solo modelo declara el precio en el perfil.
    solo_uno = BrainProfile(
        "q", "local", "http://127.0.0.1:1/v1", "m", "A", "", price=Price(0.0, 0.0)
    )
    assert price_of(solo_uno, "m") == Price(0.0, 0.0)
    assert price_of(solo_uno, "otro") is None


def test_la_contabilidad_guarda_lo_que_se_le_pase():
    uso = UsoV1()
    uso.contar("a", "m", Usage(prompt_tokens=1), None)
    assert uso.resumen()["a"]["llamadas"] == 1
    assert uso.totales()["llamadas"] == 1


def test_la_lista_de_llamadas_esta_acotada_y_los_totales_no():
    """El detalle se recorta; la cuenta y las sumas siguen siendo de todas.

    Un servidor que lleva semanas vivo no puede guardar cada llamada para
    siempre: la lista guarda las ultimas `REGISTRO_MAXIMO`, y como los totales
    son acumulados --no se calculan de la lista-- recortarla no cambia nada.
    """
    from multiagentg.infrastructure.agent_server.uso_v1 import REGISTRO_MAXIMO

    uso = UsoV1()
    for _ in range(REGISTRO_MAXIMO + 25):
        uso.contar("a", "m", Usage(prompt_tokens=1, completion_tokens=1), None)
    assert len(uso.llamadas()) == REGISTRO_MAXIMO
    resumen = uso.resumen()["a"]
    assert resumen["llamadas"] == REGISTRO_MAXIMO + 25
    assert resumen["tokens"] == {
        "prompt_tokens": REGISTRO_MAXIMO + 25,
        "completion_tokens": REGISTRO_MAXIMO + 25,
    }
    assert uso.totales()["llamadas"] == REGISTRO_MAXIMO + 25


@pytest.mark.parametrize(
    ("entrada", "salida"),
    [("2", 2), (" 3 ", 3), ("", None), ("   ", None)],
)
def test_el_tope_sigue_leyendose_del_entorno(entrada, salida):
    assert tope_del_entorno({"MAG_V1_MAX_LLAMADAS": entrada}) == salida
