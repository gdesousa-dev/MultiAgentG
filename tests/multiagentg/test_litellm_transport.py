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
    from types import SimpleNamespace

    import litellm

    def fake_complete(**kwargs):
        err = litellm.RateLimitError("lento", "openai", "m")
        err.response = SimpleNamespace(headers={"retry-after": "120"})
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
