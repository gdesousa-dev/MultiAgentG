"""Investigar: sin clave 400 honesto; con stub HTTP, resultados reales."""

import json
import urllib.request

import pytest

from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.web.investigar import InvestigacionError, investigar


class _Respuesta:
    def __init__(self, cuerpo):
        self._cuerpo = cuerpo

    def read(self):
        return self._cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_sin_clave_es_error_claro():
    with pytest.raises(InvestigacionError, match="TAVILY_API_KEY"):
        investigar("hola")


def test_con_stub_devuelve_titulo_url_resumen(monkeypatch):
    cuerpo = json.dumps(
        {"results": [{"title": "T", "url": "https://x.example", "content": "R" * 600}]}
    ).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Respuesta(cuerpo))
    hallados = investigar("hola", api_key="k")
    assert hallados[0]["titulo"] == "T"
    assert hallados[0]["url"] == "https://x.example"
    assert len(hallados[0]["resumen"]) == 500


def test_api_sin_clave_es_400(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    app = create_app(auth_token="t")
    client = TestClient(app, client=("127.0.0.1", 50000))
    body = client.post(
        "/api/investigar",
        headers={"Authorization": "Bearer t", "host": "127.0.0.1"},
        json={"consulta": "hola"},
    )
    assert body.status_code == 400


def test_api_con_stub_responde(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    cuerpo = json.dumps(
        {"results": [{"title": "T", "url": "https://x.example", "content": "R"}]}
    ).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Respuesta(cuerpo))
    app = create_app(auth_token="t")
    client = TestClient(app, client=("127.0.0.1", 50000))
    body = client.post(
        "/api/investigar",
        headers={"Authorization": "Bearer t", "host": "127.0.0.1"},
        json={"consulta": "hola"},
    )
    assert body.status_code == 200
    assert body.json()["resultados"][0]["url"] == "https://x.example"
