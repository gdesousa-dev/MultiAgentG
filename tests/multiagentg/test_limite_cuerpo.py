"""Tope del cuerpo de las peticiones (P-033).

Ni uvicorn ni starlette limitan el cuerpo: un `body: dict` se lee entero en
memoria, y se lee antes de que el handler compruebe el Bearer.
"""

import asyncio

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import limite_cuerpo, mag_api
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.limite_cuerpo import LimiteCuerpo

HEADERS = {
    "Authorization": "Bearer t",
    "host": "127.0.0.1",
    "content-type": "application/json",
}


def _cliente(tmp_path, monkeypatch, maximo=1024):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(limite_cuerpo, "MAX_BYTES_CUERPO", maximo)
    return TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))


def test_cuerpo_declarado_demasiado_grande_es_413_sin_llegar_al_handler(
    tmp_path, monkeypatch
):
    llamadas = []
    monkeypatch.setattr(
        mag_api, "alta_project", lambda *a: llamadas.append(a) or {"name": "p"}
    )
    cliente = _cliente(tmp_path, monkeypatch)
    cuerpo = '{"name": "p", "path": "' + "x" * 5000 + '"}'
    respuesta = cliente.post("/api/projects", headers=HEADERS, content=cuerpo)
    assert respuesta.status_code == 413
    assert llamadas == []
    # Antes de la auth, igual: un cliente sin Bearer no hace que se lea el cuerpo.
    sin_auth = {"host": "127.0.0.1", "content-type": "application/json"}
    assert (
        cliente.post("/api/projects", headers=sin_auth, content=cuerpo).status_code
        == 413
    )


def test_cuerpo_que_crece_sin_content_length_tambien_es_413(tmp_path, monkeypatch):
    cliente = _cliente(tmp_path, monkeypatch)

    def trozos():
        yield b'{"consulta": "'
        for _ in range(10):
            yield b"x" * 500
        yield b'"}'

    respuesta = cliente.post("/api/investigar", headers=HEADERS, content=trozos())
    assert respuesta.status_code == 413


def test_cuerpo_dentro_del_tope_llega_al_handler(tmp_path, monkeypatch):
    cliente = _cliente(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/api/investigar", headers=HEADERS, content='{"consulta": ""}'
    )
    assert respuesta.status_code == 400
    assert "consulta vacía" in respuesta.text


async def _llamar(middleware, cabeceras, trozos, metodo="POST"):
    enviados = []
    pendientes = list(trozos)

    async def receive():
        if pendientes:
            return {
                "type": "http.request",
                "body": pendientes.pop(0),
                "more_body": bool(pendientes),
            }
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(mensaje):
        enviados.append(mensaje)

    scope = {
        "type": "http",
        "method": metodo,
        "path": "/x",
        "headers": [(k.encode(), v.encode()) for k, v in cabeceras.items()],
    }
    await middleware(scope, receive, send)
    return enviados


def _inner(visto):
    async def app(scope, receive, send):
        visto.append("llamado")
        while (await receive()).get("more_body"):
            pass
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    return app


def test_subidas_multipart_y_binarias_no_se_acotan():
    for tipo in ("multipart/form-data; boundary=x", "application/octet-stream"):
        visto = []
        middleware = LimiteCuerpo(_inner(visto), maximo=10)
        enviados = asyncio.run(
            _llamar(
                middleware,
                {"content-type": tipo, "content-length": "5000"},
                [b"x" * 2500, b"x" * 2500],
            )
        )
        assert visto == ["llamado"]
        assert enviados[0]["status"] == 200


def test_json_grande_no_llega_a_la_aplicacion():
    visto = []
    middleware = LimiteCuerpo(_inner(visto), maximo=10)
    enviados = asyncio.run(
        _llamar(
            middleware,
            {"content-type": "application/json", "content-length": "5000"},
            [b"x" * 5000],
        )
    )
    assert visto == []
    assert enviados[0]["status"] == 413


def test_una_peticion_sin_cuerpo_no_se_toca():
    visto = []
    middleware = LimiteCuerpo(_inner(visto), maximo=10)
    enviados = asyncio.run(_llamar(middleware, {}, [], metodo="GET"))
    assert visto == ["llamado"]
    assert enviados[0]["status"] == 200


def test_el_tope_por_defecto_deja_pasar_una_imagen_en_base64():
    """Una captura pegada como data URL pesa unos MB: el tope no puede cortarla."""
    assert limite_cuerpo.MAX_BYTES_CUERPO >= 16 * 1024 * 1024
