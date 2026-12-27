import pytest

from multiagentg.application.brain_routing.transport import TransportFailure
from multiagentg.domain.brain import BrainModel, BrainProfile, ModelVariant
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)
from tests.multiagentg.plazos import RETENCION_S


def test_maps_profile_to_openai_compatible_call():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    respuesta = transport.complete(
        BrainProfile(
            "local", "local", "http://127.0.0.1:11434/v1", "qwen3:8b", "A", ""
        ),
        [{"role": "user", "content": "hi"}],
        None,
    )
    assert seen["model"] == "openai/qwen3:8b"
    assert seen["api_base"] == "http://127.0.0.1:11434/v1"
    assert seen["api_key"] == "ollama"
    assert "".join(c.text for c in respuesta.chunks) == "hola"


def test_auth_error_maps_to_authentication_failure():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.AuthenticationError("bad key", "openai", "gpt-x")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        transport.complete(
            BrainProfile(
                "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
            ),
            [],
            "K",
        )
    assert caught.value.kind is FailureKind.AUTHENTICATION


def test_connection_down_maps_to_upstream():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.InternalServerError("Connection error.", "openai", "m")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        transport.complete(
            BrainProfile(
                "local",
                "local",
                "http://127.0.0.1:11434/v1",
                "qwen3:8b",
                "A",
                "",
            ),
            [],
            None,
        )
    assert caught.value.kind is FailureKind.UPSTREAM
    assert caught.value.retry_after_ms is None


def test_rate_limit_lleva_retry_after_ms():
    import httpx
    import litellm

    def fake_complete(**kwargs):
        err = litellm.RateLimitError("lento", "openai", "m")
        err.response = httpx.Response(429, headers={"retry-after": "120"})
        raise err

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        transport.complete(
            BrainProfile(
                "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
            ),
            [],
            "K",
        )
    assert caught.value.kind is FailureKind.RATE_LIMIT
    assert caught.value.retry_after_ms == 120_000


def test_rate_limit_sin_cabecera_es_none():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.RateLimitError("lento", "openai", "m")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        transport.complete(
            BrainProfile(
                "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
            ),
            [],
            "K",
        )
    assert caught.value.retry_after_ms is None


def test_full_litellm_ref_passes_through_unchanged():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    transport.complete(
        BrainProfile(
            "r", "openai_compatible", "", "anthropic/claude-haiku-4-5", "B", "K"
        ),
        [],
        "K",
    )
    assert seen["model"] == "anthropic/claude-haiku-4-5"
    assert "api_base" not in seen


def test_short_name_still_assumes_openai_compatible():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    transport.complete(
        BrainProfile(
            "local", "local", "http://127.0.0.1:11434/v1", "qwen3:8b", "A", ""
        ),
        [],
        None,
    )
    assert seen["model"] == "openai/qwen3:8b"
    assert seen["api_base"] == "http://127.0.0.1:11434/v1"


def test_llamada_lleva_timeout_y_max_tokens_del_perfil():
    """Sin tope, litellm espera 6000 s y no limita la salida (P-033)."""
    from multiagentg.domain.brain import MAX_TOKENS_DEFECTO, TIMEOUT_S_DEFECTO

    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    transport.complete(
        BrainProfile("l", "local", "http://127.0.0.1:11434/v1", "m", "A", ""),
        [],
        None,
    )
    assert seen["timeout"] == TIMEOUT_S_DEFECTO
    assert seen["max_tokens"] == MAX_TOKENS_DEFECTO
    seen.clear()
    transport.complete(
        BrainProfile(
            "l",
            "local",
            "http://127.0.0.1:11434/v1",
            "m",
            "A",
            "",
            timeout_s=12.5,
            max_tokens=256,
        ),
        [],
        None,
    )
    assert seen["timeout"] == 12.5
    assert seen["max_tokens"] == 256


@pytest.mark.filterwarnings("ignore:Item 'summary' on TypedDict class:UserWarning")
def test_timeout_real_corta_la_espera_y_es_fallo_timeout():
    """Servidor que nunca contesta + litellm real: corta y dice TIMEOUT.

    litellm.Timeout no cuelga de litellm.APIError: sin mapearlo, el cliente
    recibiría un 500 pelado en vez de un fallo del cerebro. El aviso de
    pydantic que se ignora lo emite litellm al construir su primera respuesta
    (ajeno al código de mag) y el filtro «error» del proyecto lo volvería fallo.
    """
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    liberar = threading.Event()

    class Mudo(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            liberar.wait(RETENCION_S)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Mudo)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        perfil = BrainProfile(
            "l",
            "local",
            f"http://127.0.0.1:{servidor.server_port}/v1",
            "m",
            "A",
            "",
            timeout_s=0.3,
        )
        inicio = time.monotonic()
        with pytest.raises(TransportFailure) as caught:
            LiteLLMTransport().complete(
                perfil, [{"role": "user", "content": "hi"}], None
            )
        espera = time.monotonic() - inicio
    finally:
        liberar.set()
        servidor.shutdown()
        servidor.server_close()
    assert caught.value.kind is FailureKind.TIMEOUT
    # Volvió mientras el servidor aún retenía la respuesta: cortó por su plazo
    # (con los reintentos del cliente, P-054), no porque el servidor soltase.
    assert espera < RETENCION_S


def _perfil_remoto():
    return BrainProfile("r", "openai_compatible", "https://x.example/v1", "m", "B", "K")


def _peticion_http():
    import httpx

    return httpx.Request("POST", "https://x.example/v1/chat/completions")


def _respuesta_http(estado, cabeceras=None):
    import httpx

    return httpx.Response(estado, headers=cabeceras or {}, request=_peticion_http())


# Una fila por excepción de litellm que puede salir de completion(): `esperado`
# es el fallo con el que decide el router (P-067). Las subclases de BadRequest
# se prueban una a una porque en el adaptador van antes que su padre.
_EXCEPCIONES_DE_LITELLM = [
    ("AuthenticationError", FailureKind.AUTHENTICATION),
    ("PermissionDeniedError", FailureKind.PERMISSION),
    ("RateLimitError", FailureKind.RATE_LIMIT),
    ("ContextWindowExceededError", FailureKind.CONTEXT_WINDOW_EXCEEDED),
    ("ContentPolicyViolationError", FailureKind.INVALID_REQUEST),
    ("BadRequestError", FailureKind.INVALID_REQUEST),
    ("UnprocessableEntityError", FailureKind.INVALID_REQUEST),
    ("NotFoundError", FailureKind.INVALID_REQUEST),
    ("Timeout", FailureKind.TIMEOUT),
    ("ServiceUnavailableError", FailureKind.OVERLOADED),
    ("BadGatewayError", FailureKind.UPSTREAM),
    ("InternalServerError", FailureKind.UPSTREAM),
    ("APIConnectionError", FailureKind.UPSTREAM),
    ("APIError", FailureKind.UPSTREAM),
    ("APIResponseValidationError", FailureKind.UPSTREAM),
]


def _construir_excepcion(nombre):
    import litellm

    clase = getattr(litellm, nombre)
    if nombre == "APIError":
        return clase(500, "roto", "openai", "m")
    if nombre == "APIConnectionError":
        return clase("sin conexión", "openai", "m", request=_peticion_http())
    if nombre == "Timeout":
        return clase("sin respuesta", "m", "openai")
    if nombre == "PermissionDeniedError":
        return clase("prohibido", "openai", "m", response=_respuesta_http(403))
    if nombre == "UnprocessableEntityError":
        return clase("no procesable", "openai", "m", response=_respuesta_http(422))
    return clase("falla", "openai", "m")


@pytest.mark.parametrize(("nombre", "esperado"), _EXCEPCIONES_DE_LITELLM)
def test_cada_excepcion_de_litellm_se_mapea_a_su_fallo(nombre, esperado):
    """P-067: nada de litellm escapa del adaptador sin categoría.

    El router solo hace failover ante TransportFailure; una excepción de
    litellm sin mapear se saltaría el failover y acabaría en un 500 pelado.
    """
    excepcion = _construir_excepcion(nombre)

    def fake_complete(**kwargs):
        raise excepcion

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        transport.complete(_perfil_remoto(), [], "K")
    assert caught.value.kind is esperado
    assert caught.value.__cause__ is excepcion


def test_servicio_no_disponible_lleva_retry_after_ms():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.ServiceUnavailableError(
            "saturado",
            "openai",
            "m",
            response=_respuesta_http(503, {"retry-after": "7"}),
        )

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        transport.complete(_perfil_remoto(), [], "K")
    assert caught.value.kind is FailureKind.OVERLOADED
    assert caught.value.retry_after_ms == 7_000


def test_un_error_que_no_es_de_litellm_no_se_traga():
    """Un fallo de programación (aquí un ValueError) sube tal cual, sin disfraz."""

    def fake_complete(**kwargs):
        raise ValueError("bug nuestro")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(ValueError, match="bug nuestro"):
        transport.complete(_perfil_remoto(), [], "K")


# Estados HTTP reales de un servidor por socket con litellm real, sin falsear
# la frontera: prueba que el mapa cubre lo que litellm levanta de verdad (con
# 400, 404, 422, 502 y 503 sus excepciones escapaban sin mapear).
@pytest.mark.parametrize(
    ("estado", "esperado"),
    [
        (400, FailureKind.INVALID_REQUEST),
        (401, FailureKind.AUTHENTICATION),
        (404, FailureKind.INVALID_REQUEST),
        (422, FailureKind.INVALID_REQUEST),
        (429, FailureKind.RATE_LIMIT),
        (500, FailureKind.UPSTREAM),
        (502, FailureKind.UPSTREAM),
        (503, FailureKind.OVERLOADED),
    ],
)
def test_estado_http_real_se_mapea_a_fallo(estado, esperado):
    from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso

    with ServidorFalso(responder=lambda prompt: Respuesta(estado=estado)) as servidor:
        perfil = BrainProfile("l", "local", servidor.url, "m", "A", "")
        with pytest.raises(TransportFailure) as caught:
            LiteLLMTransport().complete(
                perfil, [{"role": "user", "content": "hi"}], None
            )
    assert caught.value.kind is esperado


def test_http_local_manda_none_y_conserva_el_rest_de_opciones():
    seen = {}
    mensajes = [{"role": "user", "content": "hi"}]
    herramientas = [
        {
            "type": "function",
            "function": {"name": "clock", "parameters": {"type": "object"}},
        }
    ]

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    perfil = BrainProfile(
        "l",
        "local",
        "http://127.0.0.1:11434/v1",
        "m",
        "A",
        "",
        timeout_s=12.5,
        max_tokens=256,
    )
    LiteLLMTransport(complete_fn=fake_complete).complete(
        perfil, mensajes, None, tools=herramientas
    )
    assert seen["reasoning_effort"] == "none"
    assert seen["allowed_openai_params"] == ["reasoning_effort"]
    assert seen["model"] == "openai/m"
    assert seen["messages"] == mensajes
    assert seen["tools"] == herramientas
    assert seen["api_base"] == "http://127.0.0.1:11434/v1"
    assert seen["api_key"] == "ollama"
    assert seen["timeout"] == 12.5
    assert seen["max_tokens"] == 256
    assert seen["max_retries"] == 0


def test_http_no_local_omite_reasoning_por_defecto():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    perfil = BrainProfile(
        "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
    )
    LiteLLMTransport(complete_fn=fake_complete).complete(perfil, [], "secret")
    assert "reasoning_effort" not in seen
    assert seen["api_key"] == "secret"


@pytest.mark.parametrize("kind", ["local", "openai_compatible"])
def test_http_el_reasoning_explicito_gana(kind):
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    perfil = BrainProfile(
        "p",
        kind,
        "https://x.example/v1",
        "m",
        "A",
        "K",
        reasoning_effort="future-provider-value",
    )
    LiteLLMTransport(complete_fn=fake_complete).complete(perfil, [], "secret")
    assert seen["reasoning_effort"] == "future-provider-value"
    assert seen["model"] == "openai/m"
    assert seen["api_key"] == "secret"


def test_http_un_id_resuelto_ambiguo_no_adivina_el_modelo_declarado():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    perfil = BrainProfile(
        "r",
        "openai_compatible",
        "https://x.example/v1",
        "m-fast",
        "A",
        "K",
        models=(
            BrainModel(
                "m",
                True,
                "active",
                "manual",
                variants=(ModelVariant("fast", "-fast"),),
                reasoning_effort="first-choice",
            ),
            BrainModel(
                "m-f",
                True,
                "active",
                "manual",
                variants=(ModelVariant("other", "ast"),),
                reasoning_effort="second-choice",
            ),
        ),
    )
    LiteLLMTransport(complete_fn=fake_complete).complete(perfil, [], "secret")
    assert seen["model"] == "openai/m-fast"
    assert "reasoning_effort" not in seen
