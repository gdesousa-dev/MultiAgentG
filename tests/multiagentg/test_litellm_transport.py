import pytest

from multiagentg.application.brain_routing.transport import TransportFailure
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)


def test_maps_profile_to_openai_compatible_call():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    chunks = list(
        transport.complete(
            BrainProfile(
                "local", "local", "http://127.0.0.1:11434/v1", "qwen3:8b", "A", ""
            ),
            [{"role": "user", "content": "hi"}],
            None,
        )
    )
    assert seen["model"] == "openai/qwen3:8b"
    assert seen["api_base"] == "http://127.0.0.1:11434/v1"
    assert seen["api_key"] == "ollama"
    assert "".join(c.text for c in chunks) == "hola"


def test_auth_error_maps_to_authentication_failure():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.AuthenticationError("bad key", "openai", "gpt-x")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        list(
            transport.complete(
                BrainProfile(
                    "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
                ),
                [],
                "K",
            )
        )
    assert caught.value.kind is FailureKind.AUTHENTICATION


def test_connection_down_maps_to_upstream():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.InternalServerError("Connection error.", "openai", "m")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        list(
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
        list(
            transport.complete(
                BrainProfile(
                    "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
                ),
                [],
                "K",
            )
        )
    assert caught.value.kind is FailureKind.RATE_LIMIT
    assert caught.value.retry_after_ms == 120_000


def test_rate_limit_sin_cabecera_es_none():
    import litellm

    def fake_complete(**kwargs):
        raise litellm.RateLimitError("lento", "openai", "m")

    transport = LiteLLMTransport(complete_fn=fake_complete)
    with pytest.raises(TransportFailure) as caught:
        list(
            transport.complete(
                BrainProfile(
                    "r", "openai_compatible", "https://x.example/v1", "m", "B", "K"
                ),
                [],
                "K",
            )
        )
    assert caught.value.retry_after_ms is None


def test_full_litellm_ref_passes_through_unchanged():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    list(
        transport.complete(
            BrainProfile(
                "r", "openai_compatible", "", "anthropic/claude-haiku-4-5", "B", "K"
            ),
            [],
            "K",
        )
    )
    assert seen["model"] == "anthropic/claude-haiku-4-5"
    assert "api_base" not in seen


def test_short_name_still_assumes_openai_compatible():
    seen = {}

    def fake_complete(**kwargs):
        seen.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    transport = LiteLLMTransport(complete_fn=fake_complete)
    list(
        transport.complete(
            BrainProfile(
                "local", "local", "http://127.0.0.1:11434/v1", "qwen3:8b", "A", ""
            ),
            [],
            None,
        )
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
    list(
        transport.complete(
            BrainProfile("l", "local", "http://127.0.0.1:11434/v1", "m", "A", ""),
            [],
            None,
        )
    )
    assert seen["timeout"] == TIMEOUT_S_DEFECTO
    assert seen["max_tokens"] == MAX_TOKENS_DEFECTO
    seen.clear()
    list(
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
            liberar.wait(30)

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
            list(
                LiteLLMTransport().complete(
                    perfil, [{"role": "user", "content": "hi"}], None
                )
            )
        espera = time.monotonic() - inicio
    finally:
        liberar.set()
        servidor.shutdown()
        servidor.server_close()
    assert caught.value.kind is FailureKind.TIMEOUT
    assert espera < 20
