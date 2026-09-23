import pytest

from multiagentg.application.brain_routing.router import (
    BrainRouter,
    UnknownProfileError,
)
from multiagentg.application.brain_routing.transport import (
    TextChunk,
    TransportFailure,
)
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore


@pytest.fixture
def store_two_profiles():
    profiles = {
        "local": BrainProfile(
            "local",
            "local",
            "http://127.0.0.1:11434/v1",
            "qwen3:8b",
            "A",
            "",
        ),
        "local2": BrainProfile(
            "local2",
            "local",
            "http://127.0.0.1:11434/v1",
            "qwen3:8b",
            "A",
            "",
        ),
    }
    return BrainProfileStore(profiles=profiles, default_profile="local")


class FakeTransport:
    def __init__(self, script):
        self.script = script
        self.calls = []

    def complete(self, profile, messages, api_key):
        self.calls.append(profile.name)
        kind, payload = self.script[profile.name]
        if kind == "ok":
            return [TextChunk(payload)]
        raise TransportFailure(payload)


def test_resolve_unknown_model_is_404_not_a_guess(store_two_profiles):
    router = BrainRouter(store_two_profiles, FakeTransport({}))
    with pytest.raises(UnknownProfileError):
        router.resolve("no-existe")


def test_default_profile_used_without_model(store_two_profiles):
    router = BrainRouter(store_two_profiles, FakeTransport({"local": ("ok", "hola")}))
    result = router.chat([{"role": "user", "content": "hi"}])
    assert result.text == "hola"
    assert result.profile_name == "local"
    assert result.responded_model == "qwen3:8b"
    assert result.hopped is False


def test_failover_stays_in_band(store_two_profiles):
    router = BrainRouter(
        store_two_profiles,
        FakeTransport(
            {"local": ("fail", FailureKind.UPSTREAM), "local2": ("ok", "segundo")}
        ),
    )
    result = router.chat([{"role": "user", "content": "hi"}], model="local")
    assert result.profile_name == "local2"
    assert result.hopped is True
    assert router.transport.calls == ["local", "local2"]


def test_failover_chains_and_exhausts(store_two_profiles):
    router = BrainRouter(
        store_two_profiles,
        FakeTransport(
            {
                "local": ("fail", FailureKind.UPSTREAM),
                "local2": ("fail", FailureKind.UPSTREAM),
            }
        ),
    )
    with pytest.raises(TransportFailure):
        router.chat([{"role": "user", "content": "hi"}], model="local")
    assert router.transport.calls == ["local", "local2", "local", "local2"]
