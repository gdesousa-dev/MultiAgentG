"""Endpoints /v1 reales en la rama sin vendor (Task 4).

La app es create_app() en taller: sin vendor, stub con auth propia.
Cada test aísla el store con MULTIAGENTG_HOME=tmp_path.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.application.brain_routing.transport import TransportFailure
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


def _client(app):
    # TestClient finge ser 127.0.0.1: sin esto, scope["client"] es
    # "testclient" y la auth nuestra (loopback de verdad) da 403 siempre.
    # El Bearer se sigue comprobando de verdad (ver test_v1_routes_keep_our_auth).
    return TestClient(app, client=("127.0.0.1", 50000))


def _write_toml(path, body):
    (path / "brains.toml").write_text(body, encoding="utf-8")


def _two_profiles_toml():
    return (
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n'
        '[[profiles]]\nname = "remoto"\nkind = "openai_compatible"\n'
        'base_url = "https://x.example/v1"\nmodel = "m"\n'
        'band = "B"\napi_key_env = ""\n'
    )


def test_v1_models_lists_profiles(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.get("/v1/models", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    assert [m["id"] for m in body["data"]] == ["local", "remoto"]
    assert body["data"][0] == {
        "id": "local",
        "object": "model",
        "owned_by": "local",
    }


def test_v1_chat_unknown_model_is_404(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "no-existe", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 404
    assert "no-existe" in response.text


def test_v1_without_toml_is_500_but_server_info_is_200(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))  # sin brains.toml
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.get("/v1/models", headers=HEADERS)
    assert response.status_code == 500
    assert "brains.toml" in response.text
    assert client.get("/api/server_info", headers=HEADERS).status_code == 200


def test_server_info_existe_en_cualquier_rama(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    rutas = [r.path for r in create_app(auth_token="t").routes]
    assert "/api/server_info" in rutas


def test_v1_chat_missing_key_names_the_var(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("MAG_BRAIN_X", raising=False)
    _write_toml(
        tmp_path,
        'default_profile = "x"\n'
        '[[profiles]]\nname = "x"\nkind = "openai_compatible"\n'
        'base_url = "https://x.example/v1"\nmodel = "m"\n'
        'band = "B"\napi_key_env = "MAG_BRAIN_X"\n',
    )
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 500
    assert "MAG_BRAIN_X" in response.text
    assert "secreto" not in response.text


def test_v1_chat_happy_path_streams_single_chunk_plus_done(tmp_path, monkeypatch):
    """Feliz honesto: solo se evita la red (frontera litellm.completion).

    Router real + LiteLLMTransport real (su parseo dual-shape) + endpoint
    real. Sin model en la petición: enruta por defecto. `stream: true`
    explícito: es lo que pide el cliente que quiere SSE.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    import litellm

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        assert model == "openai/qwen3:8b"
        assert api_base == "http://127.0.0.1:11434/v1"
        assert messages == [{"role": "user", "content": "hi"}]
        return {"choices": [{"message": {"content": "hola"}}]}

    monkeypatch.setattr(litellm, "completion", fake_completion)
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": "hi"}], "stream": True},
    )
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert response.headers["x-routed-via"] == "local/qwen3:8b"
    body = response.text
    assert "hola" in body
    assert "qwen3:8b" in body
    assert body.strip().endswith("data: [DONE]")


def _chat_sin_red(tmp_path, monkeypatch, cuerpo):
    """POST /v1/chat/completions con el transporte real y solo la red cortada."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    import litellm

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        return {"choices": [{"message": {"content": "hola"}}]}

    monkeypatch.setattr(litellm, "completion", fake_completion)
    client = _client(create_app(auth_token="t"))
    mensajes = {"messages": [{"role": "user", "content": "hi"}]}
    return client.post(
        "/v1/chat/completions", headers=HEADERS, json={**mensajes, **cuerpo}
    )


def _comprobar_chat_completion_json(response):
    assert response.status_code == 200
    assert "application/json" in response.headers["content-type"]
    assert response.headers["x-routed-via"] == "local/qwen3:8b"
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["id"].startswith("chatcmpl-")
    assert isinstance(body["created"], int)
    assert body["model"] == "qwen3:8b"
    assert body["choices"] == [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hola"},
            "finish_reason": "stop",
        }
    ]


def test_v1_chat_stream_false_responde_json_no_sse(tmp_path, monkeypatch):
    """P-032: `stream: false` explícito da un chat.completion JSON, no SSE."""
    response = _chat_sin_red(tmp_path, monkeypatch, {"stream": False})
    _comprobar_chat_completion_json(response)


def test_v1_chat_sin_stream_es_json_como_en_openai(tmp_path, monkeypatch):
    """Sin `stream` vale false (API OpenAI y puerta vendida); el instalador F7
    lee `choices[0].message.content` de esta respuesta sin pedir stream."""
    response = _chat_sin_red(tmp_path, monkeypatch, {})
    _comprobar_chat_completion_json(response)


def test_v1_chat_stream_null_es_json(tmp_path, monkeypatch):
    response = _chat_sin_red(tmp_path, monkeypatch, {"stream": None})
    _comprobar_chat_completion_json(response)


def test_v1_chat_stream_true_sigue_siendo_sse(tmp_path, monkeypatch):
    response = _chat_sin_red(tmp_path, monkeypatch, {"stream": True})
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    lineas = [
        linea for linea in response.text.splitlines() if linea.startswith("data: ")
    ]
    assert lineas[-1] == "data: [DONE]"
    trozo = json.loads(lineas[0].removeprefix("data: "))
    assert trozo["object"] == "chat.completion.chunk"
    assert trozo["choices"][0]["delta"] == {"role": "assistant", "content": "hola"}


def test_v1_chat_upstream_failure_is_502_without_secret(tmp_path, monkeypatch):
    """El 502 no reenvía el texto del upstream (puede traer secretos)."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())

    def boom(self, profile, messages, api_key):
        raise TransportFailure(FailureKind.UPSTREAM, "falló con sk-falso-12345")

    monkeypatch.setattr(LiteLLMTransport, "complete", boom)
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "local", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 502
    assert "sk-falso-12345" not in response.text
    # El transporte siempre falla: el ladder vuelca de local (banda A, único)
    # a remoto (banda B) y el 502 nombra al que falló en último intento,
    # no al inicial pedido.
    assert "remoto" in response.text


def test_v1_chat_forwards_resolved_api_key(tmp_path, monkeypatch):
    """La clave resuelta del entorno llega a litellm.completion (no al sentinel).

    Misma técnica que el happy-path: solo se evita la red en la frontera
    litellm.completion; router + endpoint reales.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setenv("MAG_BRAIN_X", "secreto-x")
    _write_toml(
        tmp_path,
        'default_profile = "x"\n'
        '[[profiles]]\nname = "x"\nkind = "openai_compatible"\n'
        'base_url = "https://x.example/v1"\nmodel = "m"\n'
        'band = "B"\napi_key_env = "MAG_BRAIN_X"\n',
    )
    import litellm

    seen = {}

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        seen.update(model=model, messages=messages, api_base=api_base, api_key=api_key)
        return {"choices": [{"message": {"content": "hola"}}]}

    monkeypatch.setattr(litellm, "completion", fake_completion)
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert seen["api_key"] == "secreto-x"


def test_v1_chat_502_names_last_profile_after_hop(tmp_path, monkeypatch):
    """Tras un hop, el 502 nombra el perfil del último intento, no el inicial."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(
        tmp_path,
        'default_profile = "uno"\n'
        '[[profiles]]\nname = "uno"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "m-uno"\n'
        'band = "A"\napi_key_env = ""\n'
        '[[profiles]]\nname = "dos"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "m-dos"\n'
        'band = "A"\napi_key_env = ""\n',
    )

    def boom(self, profile, messages, api_key):
        raise TransportFailure(FailureKind.UPSTREAM, "cae siempre")

    monkeypatch.setattr(LiteLLMTransport, "complete", boom)
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "uno", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 502
    assert "el perfil 'dos'" in response.text


def test_v1_routes_keep_our_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    app = create_app(auth_token="t")
    client = _client(app)
    no_auth = {"host": "127.0.0.1"}
    assert client.get("/v1/models", headers=no_auth).status_code == 401
    assert (
        client.post(
            "/v1/chat/completions",
            headers=no_auth,
            json={"model": "local", "messages": [{"role": "user", "content": "hi"}]},
        ).status_code
        == 401
    )


_SONDA_V1_CON_VENDOR = """
import json
from fastapi.testclient import TestClient
from multiagentg.infrastructure.agent_server import agent_server as a

app = a.create_app(auth_token="t")
cliente = TestClient(app, client=("127.0.0.1", 50000))
cabeceras = {"Authorization": "Bearer t", "host": "127.0.0.1"}
modelos = cliente.get("/v1/models", headers=cabeceras)
chat = cliente.post(
    "/v1/chat/completions",
    headers=cabeceras,
    json={"model": "no-existe", "messages": [{"role": "user", "content": "hola"}]},
)
print(json.dumps({
    "vendor": a.VENDOR_AVAILABLE,
    "modelos": [m["id"] for m in modelos.json()["data"]],
    "chat": [chat.status_code, chat.json()["detail"]],
}))
"""


def test_our_v1_routes_win_over_vendor(tmp_path):
    """Con el vendor montado, /v1 la contestan las rutas propias, no las suyas.

    La suite corre sin `vendor/` en la ruta, así que se comprueba en un
    proceso aparte con él (como `mag server`). Por comportamiento y no por el
    orden de `app.routes`: FastAPI envuelve los routers incluidos en objetos
    sin `path`.
    """
    _write_toml(tmp_path, _two_profiles_toml())
    raiz = Path(__file__).resolve().parents[2]
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(raiz / "src"), str(raiz / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(tmp_path)
    resultado = subprocess.run(
        [sys.executable, "-c", _SONDA_V1_CON_VENDOR],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=300,
    )
    salida = resultado.stdout.strip().splitlines()
    assert salida, resultado.stderr
    datos = json.loads(salida[-1])
    assert datos["vendor"] is True
    assert datos["modelos"] == ["local", "remoto"]
    assert datos["chat"][0] == 404
    assert "no-existe" in datos["chat"][1]


def test_v1_chat_acepta_bloques_de_imagen(tmp_path, monkeypatch):
    """Imagen pegada (data URL) llega intacta al transporte."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _write_toml(tmp_path, _two_profiles_toml())
    import litellm

    bloques = [
        {"type": "text", "text": "qué hay aquí"},
        {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="},
        },
    ]

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        assert messages == [{"role": "user", "content": bloques}]
        return {"choices": [{"message": {"content": "veo un gato"}}]}

    monkeypatch.setattr(litellm, "completion", fake_completion)
    app = create_app(auth_token="t")
    client = _client(app)
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": bloques}]},
    )
    assert response.status_code == 200
    assert "veo un gato" in response.text
