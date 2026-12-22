"""Las rutas propias autentican antes de validar el cuerpo.

FastAPI valida el cuerpo JSON antes de entrar al handler, que es donde estaba
la comprobación del Bearer: sin token, un cuerpo incompleto devolvía 422 con el
esquema de la ruta (nombres de campos y tipos) a quien no tenía permiso para
verla. Medido el 2026-09-30: 8 de las 20 rutas propias con cuerpo.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.routing import Route

from multiagentg.infrastructure.agent_server.agent_server import (
    _AuthAntesDelCuerpo,
    create_app,
)

RUTAS_CON_CUERPO = [
    ("POST", "/v1/chat/completions"),
    ("POST", "/api/brains/connect"),
    ("PATCH", "/api/brains/perfil/modelo"),
    ("POST", "/api/brains/use"),
    ("PATCH", "/api/hooks/pre_tool"),
    ("POST", "/api/projects"),
    ("POST", "/api/worktrees"),
    ("PUT", "/api/permisos"),
]


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))


@pytest.mark.parametrize(("metodo", "ruta"), RUTAS_CON_CUERPO)
def test_sin_token_es_401_y_no_revela_el_esquema(cliente, metodo, ruta):
    respuesta = cliente.request(metodo, ruta, json={}, headers={"host": "127.0.0.1"})
    assert respuesta.status_code == 401, respuesta.text
    assert "loc" not in respuesta.text and "Field required" not in respuesta.text


@pytest.mark.parametrize(("metodo", "ruta"), RUTAS_CON_CUERPO)
def test_con_token_un_cuerpo_invalido_sigue_siendo_422(cliente, metodo, ruta):
    respuesta = cliente.request(
        metodo,
        ruta,
        json={"no_es_un_campo": 1},
        headers={"host": "127.0.0.1", "Authorization": "Bearer t"},
    )
    assert respuesta.status_code == 422, respuesta.text


def test_un_origen_ajeno_sigue_siendo_403_antes_del_cuerpo(cliente):
    respuesta = cliente.post(
        "/api/brains/connect",
        json={},
        headers={
            "host": "127.0.0.1",
            "Authorization": "Bearer t",
            "Origin": "https://evil.example",
        },
    )
    assert respuesta.status_code == 403, respuesta.text


@pytest.mark.asyncio
async def test_el_rechazo_drena_el_cuerpo_crudo_antes_de_responder(
    tmp_path, monkeypatch
):
    """An early 401 must not close a socket with unread request bytes."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    recibidos = []

    async def receive():
        frame = (
            {"type": "http.request", "body": b'{"messages":', "more_body": True}
            if not recibidos
            else {"type": "http.request", "body": b"[]}", "more_body": False}
        )
        recibidos.append(frame)
        return frame

    enviados = []

    async def send(message):
        enviados.append(message)

    async def no_se_llama(scope, receive, send):
        raise AssertionError("the authorized route must not run")

    middleware = _AuthAntesDelCuerpo(
        no_se_llama,
        rutas=[Route("/v1/chat/completions", no_se_llama, methods=["POST"])],
        token="t",
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1")],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8082),
        "app": SimpleNamespace(state=SimpleNamespace(approval_token=None)),
    }
    await middleware(scope, receive, send)
    assert [frame["body"] for frame in recibidos] == [b'{"messages":', b"[]}"]
    assert enviados[0]["status"] == 401
