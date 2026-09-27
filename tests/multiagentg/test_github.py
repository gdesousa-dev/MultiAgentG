"""Device flow con stubs: iniciar, pendiente, token y whoami."""

import json
import urllib.request

import pytest

from multiagentg.infrastructure.github import dispositivo
from multiagentg.infrastructure.github.dispositivo import GitHubError


class _Respuesta:
    def __init__(self, cuerpo):
        self._cuerpo = cuerpo

    def read(self):
        return self._cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _stub(cuerpo, llamadas):
    def falso(*args, **kwargs):
        llamadas.append(args[0].full_url if args else "")
        return _Respuesta(cuerpo)

    return falso


def test_iniciar_devuelve_codigo_y_uri(monkeypatch):
    llamadas = []
    cuerpo = json.dumps(
        {
            "device_code": "d",
            "user_code": "ABCD-1234",
            "verification_uri": "https://github.com/login/device",
            "interval": 5,
        }
    ).encode()
    monkeypatch.setattr(urllib.request, "urlopen", _stub(cuerpo, llamadas))
    paso = dispositivo.iniciar("cid")
    assert paso["user_code"] == "ABCD-1234"
    assert llamadas[0].endswith("/login/device/code")


def test_sondear_pendiente_luego_token(monkeypatch):
    pendiente = json.dumps({"error": "authorization_pending"}).encode()
    token = json.dumps({"access_token": "gho_x"}).encode()
    respuestas = [_Respuesta(pendiente), _Respuesta(token)]
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: respuestas.pop(0))
    assert dispositivo.sondear("cid", "d") is None
    assert dispositivo.sondear("cid", "d") == "gho_x"


def test_sondear_denegado_es_error(monkeypatch):
    cuerpo = json.dumps({"error": "access_denied"}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", _stub(cuerpo, []))
    with pytest.raises(GitHubError):
        dispositivo.sondear("cid", "d")


def test_quien_soy(monkeypatch):
    llamadas = []
    cuerpo = json.dumps({"login": "octocat"}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", _stub(cuerpo, llamadas))
    assert dispositivo.quien_soy("gho_x") == "octocat"


def test_api_github_guarda_token_en_boveda(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.agent_server.agent_server import create_app
    from multiagentg.infrastructure.boveda import boveda

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    boveda.crear_maestra(tmp_path, "maestra-larga-1")
    app = create_app(auth_token="t")
    client = TestClient(app, client=("127.0.0.1", 50000))
    cabeceras = {"Authorization": "Bearer t", "host": "127.0.0.1"}
    assert (
        client.post(
            "/api/boveda/desbloquear",
            headers=cabeceras,
            json={"clave": "maestra-larga-1"},
        ).status_code
        == 200
    )
    cuerpo = json.dumps({"access_token": "gho_x"}).encode()
    cuerpo_quien = json.dumps({"login": "octocat"}).encode()
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: (
            _Respuesta(cuerpo_quien)
            if "api.github.com" in (a[0].full_url if a else "")
            else _Respuesta(cuerpo)
        ),
    )
    r = client.post(
        "/api/github/sondear",
        headers=cabeceras,
        json={"client_id": "cid", "device_code": "d"},
    )
    assert r.status_code == 200
    assert r.json() == {"pendiente": False, "login": "octocat"}
    assert "gho_x" not in r.text
