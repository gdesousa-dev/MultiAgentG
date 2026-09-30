"""Updater: compara y nunca bloquea sin red."""

import json
import urllib.request

from multiagentg.infrastructure.actualizar.check import comprobar


class _Respuesta:
    def __init__(self, cuerpo):
        self._cuerpo = cuerpo

    def read(self):
        return self._cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_hay_nueva_cuando_remota_mayor(monkeypatch):
    cuerpo = json.dumps({"tag_name": "v99.0.0"}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Respuesta(cuerpo))
    r = comprobar()
    assert r["hay_nueva"] is True and r["estado"] == "ok"


def test_sin_red_estado_desconocido(monkeypatch):
    def revienta(*a, **k):
        raise OSError("sin red")

    monkeypatch.setattr(urllib.request, "urlopen", revienta)
    r = comprobar()
    assert r == {
        "local": r["local"],
        "remota": None,
        "hay_nueva": False,
        "estado": "desconocido",
    }


def test_api_actualizaciones(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.agent_server.agent_server import create_app

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    cuerpo = json.dumps({"tag_name": "v99.0.0"}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Respuesta(cuerpo))
    app = create_app(auth_token="t")
    client = TestClient(app, client=("127.0.0.1", 50000))
    body = client.get(
        "/api/actualizaciones",
        headers={"Authorization": "Bearer t", "host": "127.0.0.1"},
    )
    assert body.status_code == 200
    assert body.json()["hay_nueva"] is True
