"""API de cerebros para la UI: lista, catálogo, connect, toggle, use.

Lleva la superficie de `mag brain` al navegador. Auth Bearer nuestra;
la clave remota viaja solo en el body de connect y jamás se guarda.
"""

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


def _client(app):
    return TestClient(app, client=("127.0.0.1", 50000))


def _base_toml():
    return (
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n'
    )


def test_brains_list_muestra_toggles(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(_base_toml(), encoding="utf-8")
    body = _client(create_app(auth_token="t")).get("/api/brains", headers=HEADERS)
    assert body.status_code == 200
    datos = body.json()
    assert datos["default"] == "local"
    assert datos["providers"][0]["name"] == "local"
    assert datos["providers"][0]["models"] == [
        {"id": "qwen3:8b", "enabled": True, "status": "active", "origen": "único"}
    ]
    assert datos["providers"][0]["key"] == "none"


def test_brains_providers_catalogo_con_busqueda(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(_base_toml(), encoding="utf-8")
    body = _client(create_app(auth_token="t")).get(
        "/api/brains/providers", headers=HEADERS, params={"q": "gem"}
    )
    assert body.status_code == 200
    nombres = [p["name"] for p in body.json()["providers"]]
    assert "gemini" in nombres and "openai" not in nombres


def test_brains_toggle_y_use(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(
        _base_toml() + '[[profiles.models]]\nid = "qwen3:8b"\nenabled = true\n'
        'status = "active"\norigen = "vivo"\n',
        encoding="utf-8",
    )
    client = _client(create_app(auth_token="t"))
    apaga = client.patch(
        "/api/brains/local/qwen3:8b", headers=HEADERS, json={"enabled": False}
    )
    assert apaga.status_code == 200
    assert apaga.json()["enabled"] is False
    usa = client.post(
        "/api/brains/use",
        headers=HEADERS,
        json={"perfil": "local", "modelo": "qwen3:8b"},
    )
    assert usa.status_code == 200
    assert usa.json()["default"] == "local"


def test_brains_connect_sin_modelos_es_400(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(_base_toml(), encoding="utf-8")
    body = _client(create_app(auth_token="t")).post(
        "/api/brains/connect",
        headers=HEADERS,
        json={"name": "nada", "base_url": "http://127.0.0.1:1/v1", "key": "k"},
    )
    assert body.status_code == 400


@contextlib.contextmanager
def _ollama_falso():
    """Servidor local que, como Ollama, solo contesta bajo /v1."""

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/v1/models":
                self.send_response(404)
                self.end_headers()
                return
            cuerpo = json.dumps({"data": [{"id": "qwen3:8b"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_port}"
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_brains_connect_ollama_sin_v1_normaliza_y_descubre(tmp_path, monkeypatch):
    """P-032: la URL sin /v1 daba 0 en vivo y un defecto que no está instalado."""
    from multiagentg.infrastructure.brain_profiles.profiles import load_brain_profiles

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    with _ollama_falso() as base:
        respuesta = _client(create_app(auth_token="t")).post(
            "/api/brains/connect",
            headers=HEADERS,
            json={"name": "ollama", "base_url": base, "kind": "local"},
        )
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["models"] == ["qwen3:8b"]
    assert datos["base_url"] == base + "/v1"
    assert datos["vivos"] == 1
    assert "aviso" not in datos
    perfil = load_brain_profiles(tmp_path).profiles["ollama"]
    assert perfil.base_url == base + "/v1"
    assert perfil.model == "qwen3:8b"


def test_brains_connect_avisa_si_ningun_modelo_esta_en_vivo(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _client(create_app(auth_token="t")).post(
        "/api/brains/connect",
        headers=HEADERS,
        json={"name": "ollama", "base_url": "http://127.0.0.1:1", "kind": "local"},
    )
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["vivos"] == 0
    assert "0 modelos en vivo" in datos["aviso"]
    assert datos["base_url"] == "http://127.0.0.1:1/v1"


def test_brains_sin_bearer_es_401(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(_base_toml(), encoding="utf-8")
    body = _client(create_app(auth_token="t")).get("/api/brains")
    assert body.status_code in (401, 403)


def test_boveda_ciclo_y_v1_usa_boveda(tmp_path, monkeypatch):
    import litellm

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text(
        'default_profile = "x"\n'
        '[[profiles]]\nname = "x"\nkind = "openai_compatible"\n'
        'base_url = "https://x.example/v1"\nmodel = "m"\n'
        'band = "B"\napi_key_env = "MAG_BRAIN_X"\n',
        encoding="utf-8",
    )
    client = _client(create_app(auth_token="t"))
    assert client.get("/api/boveda", headers=HEADERS).json() == {
        "existe": False,
        "desbloqueada": False,
    }
    assert (
        client.post(
            "/api/boveda/crear", headers=HEADERS, json={"clave": "maestra-larga-1"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/boveda/desbloquear", headers=HEADERS, json={"clave": "mal"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/boveda/desbloquear",
            headers=HEADERS,
            json={"clave": "maestra-larga-1"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/boveda/secretos",
            headers=HEADERS,
            json={"nombre": "MAG_BRAIN_X", "valor": "sk-boveda"},
        ).status_code
        == 200
    )

    vistos = []

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        vistos.append(api_key)
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(litellm, "completion", fake_completion)
    respuesta = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert respuesta.status_code == 200
    assert vistos == ["sk-boveda"]


def test_brains_list_sin_fichero_es_lista_vacia(tmp_path, monkeypatch):
    """Primer arranque, sin brains.toml: la UI recibe una lista vacía, no un 500.

    `default` sigue siendo texto (la pantalla de cerebros lo guarda como
    string): vacío significa «ninguno».
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _client(create_app(auth_token="t")).get("/api/brains", headers=HEADERS)
    assert respuesta.status_code == 200
    assert respuesta.json() == {"default": "", "providers": []}


def test_brains_list_sin_fichero_sigue_pidiendo_bearer(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _client(create_app(auth_token="t")).get("/api/brains")
    assert respuesta.status_code in (401, 403)


def test_brains_list_con_fichero_roto_sigue_siendo_500(tmp_path, monkeypatch):
    """Solo la ausencia del fichero es «lista vacía»: uno roto se dice."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text("esto no es [toml", encoding="utf-8")
    respuesta = _client(create_app(auth_token="t")).get("/api/brains", headers=HEADERS)
    assert respuesta.status_code == 500
    assert "brains.toml" in respuesta.text


def test_brains_primer_connect_sin_fichero_y_luego_lista(tmp_path, monkeypatch):
    """El camino de primer uso completo: vacío, connect crea el fichero, lista."""
    from multiagentg.infrastructure.brain_discovery import discovery

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(discovery, "vivo", lambda base_url, key="": ["qwen3:8b"])
    client = _client(create_app(auth_token="t"))
    assert client.get("/api/brains", headers=HEADERS).json()["providers"] == []
    conectado = client.post(
        "/api/brains/connect",
        headers=HEADERS,
        json={"name": "ollama", "base_url": "http://127.0.0.1:11434/v1"},
    )
    assert conectado.status_code == 200
    despues = client.get("/api/brains", headers=HEADERS).json()
    assert despues["default"] == "ollama"
    assert [p["name"] for p in despues["providers"]] == ["ollama"]


def test_brains_providers_sin_fichero_lista_los_conocidos_sin_conectar(
    tmp_path, monkeypatch
):
    """P-032: sin brains.toml el catálogo respondía 500 «no se puede leer».

    Es el mismo primer arranque que ya resuelve `/api/brains`: la UI pide el
    catálogo para escoger un proveedor y todavía no hay ninguno conectado.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _client(create_app(auth_token="t")).get(
        "/api/brains/providers", headers=HEADERS
    )
    assert respuesta.status_code == 200
    proveedores = respuesta.json()["providers"]
    assert {"openai", "ollama", "gemini"} <= {p["name"] for p in proveedores}
    assert all(p["connected"] is False for p in proveedores)
    assert all(isinstance(p["known"], int) for p in proveedores)


def test_brains_providers_sin_fichero_admite_la_busqueda(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _client(create_app(auth_token="t")).get(
        "/api/brains/providers", headers=HEADERS, params={"q": "gem"}
    )
    assert respuesta.status_code == 200
    nombres = [p["name"] for p in respuesta.json()["providers"]]
    assert "gemini" in nombres and "openai" not in nombres


def test_brains_providers_sin_fichero_sigue_pidiendo_bearer(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _client(create_app(auth_token="t")).get("/api/brains/providers")
    assert respuesta.status_code in (401, 403)


def test_brains_providers_con_fichero_roto_sigue_siendo_500(tmp_path, monkeypatch):
    """Como en `/api/brains`: solo la ausencia del fichero es «ninguno conectado»."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "brains.toml").write_text("esto no es [toml", encoding="utf-8")
    respuesta = _client(create_app(auth_token="t")).get(
        "/api/brains/providers", headers=HEADERS
    )
    assert respuesta.status_code == 500
    assert "brains.toml" in respuesta.text


def test_brains_providers_marca_conectado_al_perfil_que_existe(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    texto = _base_toml()
    texto = texto.replace('default_profile = "local"', 'default_profile = "ollama"')
    texto = texto.replace('name = "local"', 'name = "ollama"')
    (tmp_path / "brains.toml").write_text(texto, encoding="utf-8")
    respuesta = _client(create_app(auth_token="t")).get(
        "/api/brains/providers", headers=HEADERS
    )
    conectados = {p["name"] for p in respuesta.json()["providers"] if p["connected"]}
    assert conectados == {"ollama"}
