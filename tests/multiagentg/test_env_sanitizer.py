"""The product's own environment sanitizer, replacing the vendored one.

Proven: sensitive keys are dropped, prefixed credential slots are dropped,
AI_AGENT defaults to openhands, LD_LIBRARY_PATH_ORIG is restored.
"""

from multiagentg.infrastructure.env_sanitizer import sanitized_env


def test_drops_sensitive_env_vars(monkeypatch):
    monkeypatch.setenv("SESSION_API_KEY", "legacy-key")
    monkeypatch.setenv("OH_SECRET_KEY", "cipher-key")
    monkeypatch.setenv("OH_SESSION_API_KEYS_0", "slot-0")
    monkeypatch.setenv("OH_SESSION_API_KEYS_1", "slot-1")
    monkeypatch.setenv("MAG_SERVER_TOKEN", "prod-token")
    monkeypatch.setenv("NORMAL_VAR", "keep-me")

    cleaned = sanitized_env()

    assert cleaned.get("SESSION_API_KEY") is None
    assert cleaned.get("OH_SECRET_KEY") is None
    assert cleaned.get("OH_SESSION_API_KEYS_0") is None
    assert cleaned.get("OH_SESSION_API_KEYS_1") is None
    assert cleaned.get("MAG_SERVER_TOKEN") is None
    assert cleaned.get("NORMAL_VAR") == "keep-me"


def test_sets_ai_agent_when_absent(monkeypatch):
    monkeypatch.delenv("AI_AGENT", raising=False)
    assert sanitized_env()["AI_AGENT"] == "openhands"


def test_keeps_existing_ai_agent(monkeypatch):
    monkeypatch.setenv("AI_AGENT", "custom")
    assert sanitized_env()["AI_AGENT"] == "custom"


def test_restores_ld_library_path_from_orig(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/wrong/lib")
    assert sanitized_env()["LD_LIBRARY_PATH"] == "/usr/local/lib"


def test_removes_ld_library_path_when_orig_empty(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/some/lib")
    assert sanitized_env().get("LD_LIBRARY_PATH") is None


def test_accepts_explicit_mapping():
    result = sanitized_env({"PATH": "/usr/bin", "SESSION_API_KEY": "x"})
    assert result == {"PATH": "/usr/bin", "AI_AGENT": "openhands"}


def test_does_not_mutate_input_mapping():
    original = {"PATH": "/usr/bin", "MAG_SERVER_TOKEN": "secret"}
    original_copy = dict(original)
    sanitized_env(original)
    assert original == original_copy


def test_empty_env_returns_just_ai_agent(monkeypatch):
    monkeypatch.delenv("AI_AGENT", raising=False)
    result = sanitized_env({})
    assert result == {"AI_AGENT": "openhands"}
