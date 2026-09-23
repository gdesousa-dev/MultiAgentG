"""Sonda viva: completion real contra Ollama local si responde."""

import json
import socket
import urllib.request

import pytest


def _ollama_up():
    try:
        socket.create_connection(("127.0.0.1", 11434), timeout=2).close()
        return True
    except OSError:
        return False


def _first_local_model():
    """Primer modelo listado por /api/tags, o None si no hay ninguno.

    Solo lee (GET): nunca descarga ni instala nada.
    """
    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:11434/api/tags", timeout=2
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except OSError:
        return None
    models = payload.get("models", []) if isinstance(payload, dict) else []
    names = [m.get("name") for m in models if isinstance(m, dict) and m.get("name")]
    return names[0] if names else None


@pytest.mark.skipif(not _ollama_up(), reason="sin Ollama en 127.0.0.1:11434")
def test_live_completion_through_router(tmp_path, monkeypatch):
    from multiagentg.application.brain_routing.router import BrainRouter
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    model = _first_local_model()
    if not model:
        pytest.skip("Ollama sin modelos descargados; no se descarga nada")
    (tmp_path / "brains.toml").write_text(
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\n'
        f'model = "{model}"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    store = load_brain_profiles(tmp_path)
    router = BrainRouter(store, LiteLLMTransport())
    result = router.chat([{"role": "user", "content": "di hola"}])
    assert result.text.strip() != ""
    assert result.responded_model != ""
