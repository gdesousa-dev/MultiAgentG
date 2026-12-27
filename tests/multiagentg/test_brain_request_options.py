"""Request-scoped generation and affinity options of one brain call (spec 039).

R4 and R5: the optional values travel from the route's body and session header
through the router to the transport without becoming global state; when
nothing is requested the upstream request is the one of always, field for
field; and a provider finish reason is carried back so the protocol adapters
can tell a normal stop from a capped output.
"""

import json
from dataclasses import replace

import pytest

from multiagentg.application.brain_routing.router import BrainRouter
from multiagentg.application.brain_routing.transport import (
    Completion,
    RequestOptions,
    TextChunk,
    TransportFailure,
)
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore
from multiagentg.infrastructure.brain_profiles.transporte_websocket import (
    TransporteWebsocket,
)
from tests.multiagentg.servidor_falso import ServidorFalso

_OPCIONES = RequestOptions(
    max_tokens=128,
    temperature=0.2,
    top_p=0.9,
    reasoning_effort="high",
    tool_choice="auto",
    parallel_tool_calls=True,
    session_id="sesion-de-prueba-1",
)


def _perfil(nombre="local", banda="A", modelo="m", **declaraciones):
    return BrainProfile(
        nombre,
        "openai_compatible",
        declaraciones.pop("base_url", "https://x.example/v1"),
        modelo,
        banda,
        "",
        **declaraciones,
    )


def _tienda(*perfiles):
    return BrainProfileStore(
        profiles={perfil.name: perfil for perfil in perfiles},
        default_profile=perfiles[0].name,
    )


# --- the router carries them, request-scoped ----------------------------------


class TransporteQueAnota:
    """Contesta el primero que no falla y anota lo que recibió cada intento."""

    def __init__(self, fallan=()):
        self.fallan = set(fallan)
        self.llamadas = []

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        self.llamadas.append((profile.name, options))
        if profile.name in self.fallan:
            raise TransportFailure(FailureKind.UPSTREAM, f"cae {profile.name}")
        return Completion((TextChunk("hola"),))


def test_the_router_hands_the_options_to_the_transport():
    transporte = TransporteQueAnota()
    router = BrainRouter(_tienda(_perfil()), transporte)
    router.chat([{"role": "user", "content": "hi"}], options=_OPCIONES)
    assert transporte.llamadas == [("local", _OPCIONES)]


def test_without_options_the_transport_call_is_the_legacy_one():
    """R4: omitting every new option preserves the previous call exactly.

    The transport below is the shape every existing test and caller has, with
    no `options` parameter at all: the router must not pass one when nothing
    was requested, or the legacy call would fail on an unexpected keyword.
    """
    visto = {}

    class TransporteDeSiempre:
        def complete(self, profile, messages, api_key, *, tools=None):
            visto.update(tools=tools)
            return Completion((TextChunk("hola"),))

    router = BrainRouter(_tienda(_perfil()), TransporteDeSiempre())
    router.chat([{"role": "user", "content": "hi"}])
    assert visto == {"tools": None}


def test_every_failover_attempt_carries_the_same_options():
    """R4: the options are of the request, not of the first attempt."""
    transporte = TransporteQueAnota(fallan={"caido"})
    router = BrainRouter(
        _tienda(_perfil("caido", "A"), _perfil("vivo", "A")), transporte
    )
    resultado = router.chat(
        [{"role": "user", "content": "hi"}], model="caido", options=_OPCIONES
    )
    assert resultado.profile_name == "vivo"
    assert [opciones for _nombre, opciones in transporte.llamadas] == [
        _OPCIONES,
        _OPCIONES,
    ]


# --- the HTTP transport maps them ---------------------------------------------


def _http(perfil=None, opciones=None, respuesta=None):
    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return respuesta or {"choices": [{"message": {"content": "hola"}}]}

    LiteLLMTransport(complete_fn=falso).complete(
        perfil or _perfil(), [], None, options=opciones
    )
    return visto


def test_the_http_transport_maps_every_generation_option():
    visto = _http(opciones=_OPCIONES)
    assert visto["max_tokens"] == 128
    assert visto["temperature"] == 0.2
    assert visto["top_p"] == 0.9
    assert visto["reasoning_effort"] == "high"
    assert visto["tool_choice"] == "auto"
    assert visto["parallel_tool_calls"] is True


def test_the_requested_output_is_capped_by_the_profile_max():
    """R4: the requested cap can only lower the profile's declared one."""
    visto = _http(
        perfil=_perfil(max_tokens=100),
        opciones=RequestOptions(max_tokens=500),
    )
    assert visto["max_tokens"] == 100
    visto = _http(
        perfil=_perfil(max_tokens=100),
        opciones=RequestOptions(max_tokens=50),
    )
    assert visto["max_tokens"] == 50


def test_without_options_the_http_kwargs_are_exactly_the_legacy_ones():
    visto = _http()
    assert set(visto) == {
        "model",
        "messages",
        "api_key",
        "timeout",
        "max_tokens",
        "max_retries",
        "api_base",
    }


def test_the_session_travels_only_as_request_affinity():
    visto = _http(opciones=RequestOptions(session_id="sesion-de-prueba-1"))
    assert visto["litellm_session_id"] == "sesion-de-prueba-1"
    assert visto["extra_headers"] == {"x-litellm-session-id": "sesion-de-prueba-1"}
    assert "metadata" not in visto


def test_no_session_no_affinity():
    visto = _http(opciones=RequestOptions(temperature=0.5))
    assert not {"litellm_session_id", "extra_headers", "metadata"} & set(visto)


def _por_la_libreria(opciones):
    """One call through the real `litellm.completion` to a real loopback server."""
    with ServidorFalso() as servidor:
        LiteLLMTransport().complete(
            _perfil(base_url=servidor.url),
            [{"role": "user", "content": "hi"}],
            None,
            options=opciones,
        )
        (peticion,) = servidor.chats()
    return peticion


def test_the_session_reaches_the_backend_as_a_header():
    """R5: what leaves the process, not what was handed to the library."""
    peticion = _por_la_libreria(RequestOptions(session_id="sesion-de-prueba-1"))
    assert peticion.cabeceras["x-litellm-session-id"] == "sesion-de-prueba-1"
    assert "sesion-de-prueba-1" not in json.dumps(peticion.cuerpo)


def test_the_library_reads_the_session_for_its_own_affinity_header(monkeypatch):
    """For a host with a native affinity header the library fills it itself.

    The host is the false part: the loopback server is declared to be one.
    """
    monkeypatch.setattr(
        "litellm.main.get_provider_affinity_header",
        lambda api_base: "x-opencode-session",
    )
    peticion = _por_la_libreria(RequestOptions(session_id="sesion-de-prueba-1"))
    assert peticion.cabeceras["x-opencode-session"] == "sesion-de-prueba-1"


def test_without_a_session_no_affinity_header_leaves():
    peticion = _por_la_libreria(RequestOptions(temperature=0.5))
    assert "x-litellm-session-id" not in peticion.cabeceras
    assert "x-opencode-session" not in peticion.cabeceras


# --- a request's effort against the brain's own one (P-103) -------------------


def _local(**declaraciones):
    """A local brain: without an explicit value its calls disable reasoning."""
    return replace(_perfil(**declaraciones), kind="local")


@pytest.mark.parametrize("declarado", [None, "medium"])
def test_a_requested_effort_wins_over_the_one_of_the_brain(declarado):
    """The brain's value is what a call gets when it asks for nothing."""
    perfil = _local(reasoning_effort=declarado)
    pedido = RequestOptions(reasoning_effort="low")
    assert _http(perfil=perfil, opciones=pedido)["reasoning_effort"] == "low"
    trama, _visto = _ws(perfil=perfil, opciones=pedido)
    assert trama["reasoning_effort"] == "low"


@pytest.mark.parametrize(
    ("declarado", "esperado"), [(None, "none"), ("medium", "medium")]
)
def test_other_options_do_not_drop_the_effort_of_the_brain(declarado, esperado):
    """A harness that sends its session and a cap says nothing about reasoning."""
    perfil = _local(reasoning_effort=declarado)
    otras = RequestOptions(max_tokens=16, session_id="sesion-de-prueba-1")
    assert _http(perfil=perfil, opciones=otras)["reasoning_effort"] == esperado
    trama, _visto = _ws(perfil=perfil, opciones=otras)
    assert trama["reasoning_effort"] == esperado


@pytest.mark.parametrize(
    ("opciones", "esperado"),
    [(None, "none"), (RequestOptions(reasoning_effort="low"), "low")],
)
def test_the_effort_of_a_local_brain_leaves_through_the_library(opciones, esperado):
    """What the backend receives: the library knows no local model by name."""
    with ServidorFalso() as servidor:
        LiteLLMTransport().complete(
            _local(base_url=servidor.url),
            [{"role": "user", "content": "hi"}],
            None,
            options=opciones,
        )
        (peticion,) = servidor.chats()
    assert peticion.cuerpo["reasoning_effort"] == esperado
    assert "allowed_openai_params" not in peticion.cuerpo


def test_a_local_model_named_like_a_hosted_one_still_gets_its_effort():
    """The library refuses the field, before calling, for the names it knows.

    A local server may publish its model under one of them, and there the
    default of the local brains must not turn every call into a refusal.
    """
    with ServidorFalso() as servidor:
        LiteLLMTransport().complete(
            _local(base_url=servidor.url, modelo="gpt-3.5-turbo"),
            [{"role": "user", "content": "hi"}],
            None,
        )
        (peticion,) = servidor.chats()
    assert peticion.cuerpo["reasoning_effort"] == "none"


def test_the_websocket_destination_keeps_the_options_and_the_effort():
    """The model that declares the websocket is called with both."""
    visto = {}

    class WebsocketQueAnota:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            visto.update(profile=profile, options=options)
            return Completion((TextChunk("hola"),))

    LiteLLMTransport(transporte_websocket=WebsocketQueAnota()).complete(
        _local(transport="websocket", reasoning_effort="medium"),
        [],
        None,
        options=_OPCIONES,
    )
    assert visto["profile"].reasoning_effort == "medium"
    assert visto["options"] == _OPCIONES


# --- the websocket transport maps them ---------------------------------------


class ConexionFalsa:
    def __init__(self, respuesta=""):
        self.respuesta = respuesta
        self.enviado = []
        self.cabeceras = None

    def __enter__(self):
        return self

    def __exit__(self, *tipo):
        return None

    def send(self, mensaje):
        self.enviado.append(mensaje)

    def recv(self, timeout=None):
        return self.respuesta


def _ws(perfil=None, opciones=None):
    conexion = ConexionFalsa(
        json.dumps({"choices": [{"message": {"content": "hola"}}]})
    )
    visto = {}

    def abrir(uri, *, cabeceras, timeout_s):
        visto["cabeceras"] = cabeceras
        return conexion

    TransporteWebsocket(conectar=abrir).complete(
        perfil or _perfil(transport="websocket"), [], None, options=opciones
    )
    return json.loads(conexion.enviado[0]), visto


def test_the_websocket_frame_carries_the_generation_options():
    trama, _visto = _ws(opciones=_OPCIONES)
    assert trama["max_tokens"] == 128
    assert trama["temperature"] == 0.2
    assert trama["top_p"] == 0.9
    assert trama["reasoning_effort"] == "high"
    assert trama["tool_choice"] == "auto"
    assert trama["parallel_tool_calls"] is True


def test_the_websocket_frame_caps_at_the_profile_max():
    trama, _visto = _ws(
        perfil=_perfil(transport="websocket", max_tokens=100),
        opciones=RequestOptions(max_tokens=500),
    )
    assert trama["max_tokens"] == 100


def test_the_websocket_handshake_carries_the_session_header():
    _trama, visto = _ws(opciones=RequestOptions(session_id="sesion-de-prueba-1"))
    assert ("x-litellm-session-id", "sesion-de-prueba-1") in visto["cabeceras"]


def test_the_websocket_without_options_is_the_legacy_frame():
    trama, visto = _ws()
    assert trama == {
        "model": "m",
        "messages": [],
        "max_tokens": 4096,
    }
    assert visto["cabeceras"] is None


# --- the finish reason comes back --------------------------------------------


def test_the_provider_finish_reason_travels_to_the_router_result():
    respuesta = {
        "choices": [{"message": {"content": "cortado"}, "finish_reason": "length"}]
    }
    router = BrainRouter(
        _tienda(_perfil()),
        LiteLLMTransport(complete_fn=lambda **kwargs: respuesta),
    )
    resultado = router.chat([{"role": "user", "content": "hi"}])
    assert resultado.finish_reason == "length"


def test_an_absent_finish_reason_stays_none():
    router = BrainRouter(
        _tienda(_perfil()),
        LiteLLMTransport(
            complete_fn=lambda **kwargs: {"choices": [{"message": {"content": "hola"}}]}
        ),
    )
    assert router.chat([{"role": "user", "content": "hi"}]).finish_reason is None


def test_the_finish_reason_of_a_tool_call_is_read_from_the_choice():
    respuesta = {
        "choices": [
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "f", "arguments": "{}"},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ]
    }
    completado = LiteLLMTransport(complete_fn=lambda **kwargs: respuesta).complete(
        _perfil(), [], None
    )
    assert completado.finish_reason == "tool_calls"


def test_request_options_is_immutable_and_empty_when_nothing_is_set():
    assert RequestOptions().is_empty()
    assert not _OPCIONES.is_empty()
    campo = "temperature"
    with pytest.raises(AttributeError):
        setattr(_OPCIONES, campo, 1.0)


def test_the_session_value_is_ascii_bounded():
    """R5: 8-128 ASCII letters/digits/_/-; anything else is refused, never cut."""
    from multiagentg.infrastructure.agent_server.harness_protocols import (
        InvalidSessionId,
        session_from_headers,
    )

    assert session_from_headers({"x-opencode-session": "a" * 8}) == "a" * 8
    assert session_from_headers({"x-opencode-session": "A-b_9" * 25}) == "A-b_9" * 25
    for malo in ("corta", "a" * 129, "con espacio", "acentuada-á", "punto.", ""):
        with pytest.raises(InvalidSessionId):
            session_from_headers({"x-opencode-session": malo})
