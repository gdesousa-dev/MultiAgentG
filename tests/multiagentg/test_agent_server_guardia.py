"""La guardia del servidor vendido: claves en tiempo constante y sin clave en la URL.

Son piezas puras (sin importar el vendor): entran en la suite normal. Que el
vendor las use de verdad se prueba en `test_vendor_auth.py`, en un proceso aparte.
"""

import logging
import secrets

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from multiagentg.infrastructure.agent_server.guardia import (
    CIERRE_CLIENTE_AJENO,
    ClavesDeSesion,
    HostOriginGuard,
    RedactaClaveDeSesion,
    SinClaveEnLaUrl,
    instalar_filtro_de_logs,
)


@pytest.mark.parametrize("claves", [[], [""], ["buena", ""], [None], [b"bytes"]])
def test_claves_de_sesion_rechaza_una_lista_vacia_o_con_huecos(claves):
    # Fail-closed al arrancar: una lista vacía abriría la auth del vendor
    # (`if not config.session_api_keys: return`).
    with pytest.raises(ValueError, match="clave"):
        ClavesDeSesion(claves)


def test_claves_de_sesion_reconoce_solo_su_clave():
    claves = ClavesDeSesion(["secreto-uno", "secreto-dos"])
    assert "secreto-uno" in claves
    assert "secreto-dos" in claves
    assert "secreto-tres" not in claves
    assert "secreto" not in claves
    assert "secreto-uno-y-mas" not in claves
    assert "" not in claves
    assert None not in claves
    assert 42 not in claves
    assert b"secreto-uno" not in claves


def test_claves_de_sesion_es_una_lista_normal_para_el_resto_del_vendor():
    claves = ClavesDeSesion(["a", "b"])
    assert isinstance(claves, list)
    assert claves and claves[0] == "a" and len(claves) == 2
    assert list(claves) == ["a", "b"]


@pytest.mark.parametrize("intento", ["ñandú", "\udc80", "clave\x00", "🔑" * 40])
def test_claves_de_sesion_no_revienta_con_texto_raro(intento):
    # secrets.compare_digest con str no ASCII lanza TypeError (500 en vez de 401).
    assert intento not in ClavesDeSesion(["secreto"])
    assert intento in ClavesDeSesion(["secreto", intento])


def test_claves_de_sesion_compara_en_tiempo_constante(monkeypatch):
    llamadas: list[tuple[bytes, bytes]] = []
    real = secrets.compare_digest

    def espia(a, b):
        llamadas.append((a, b))
        return real(a, b)

    monkeypatch.setattr(secrets, "compare_digest", espia)
    claves = ClavesDeSesion(["uno", "dos", "tres"])
    assert "uno" in claves
    # Sin cortocircuito: aunque acierte la primera, mira todas.
    assert len(llamadas) == 3
    llamadas.clear()
    assert "otra" not in claves
    assert len(llamadas) == 3


def _app_de_sockets() -> TestClient:
    async def eco(websocket):
        await websocket.accept()
        await websocket.send_text("hola")
        await websocket.close()

    async def texto(request):
        return PlainTextResponse("http " + request.url.query)

    base = Starlette(
        routes=[WebSocketRoute("/sockets/x", eco), Route("/http", texto)],
    )
    return TestClient(SinClaveEnLaUrl(base))


def test_el_socket_sin_clave_en_la_url_conecta():
    cliente = _app_de_sockets()
    with cliente.websocket_connect("/sockets/x") as ws:
        assert ws.receive_text() == "hola"
    with cliente.websocket_connect("/sockets/x?resend_mode=all") as ws:
        assert ws.receive_text() == "hola"


@pytest.mark.parametrize(
    "consulta",
    [
        "session_api_key=abc",
        "session_api_key=",
        "resend_mode=all&session_api_key=abc",
        "session%5Fapi%5Fkey=abc",
    ],
)
def test_el_socket_con_la_clave_en_la_url_se_rechaza_sin_aceptar(consulta):
    cliente = _app_de_sockets()
    with (
        pytest.raises(WebSocketDisconnect) as caida,
        cliente.websocket_connect("/sockets/x?" + consulta),
    ):
        pass
    assert caida.value.code == 4001


def test_la_guardia_de_sockets_no_toca_el_http():
    cliente = _app_de_sockets()
    # La clave por query no es una vía de auth de HTTP; eso no lo decide esta guardia.
    assert cliente.get("/http?session_api_key=abc").text == "http session_api_key=abc"


def _app_guardiada(puerto: int | None = 5000) -> TestClient:
    async def eco(websocket):
        await websocket.accept()
        await websocket.send_text("hola")
        await websocket.close()

    async def texto(request):
        return PlainTextResponse("http " + request.headers.get("host", ""))

    base = Starlette(
        routes=[WebSocketRoute("/sockets/x", eco), Route("/http", texto)],
    )
    # El base_url fija el puerto de la conexion: es el que el middleware usa
    # como esperado cuando no se le pasa uno al montarla.
    return TestClient(
        HostOriginGuard(base, puerto=puerto), base_url="http://127.0.0.1:5000"
    )


@pytest.mark.parametrize(
    "cabeceras",
    [
        {"host": "127.0.0.1"},
        {"host": "127.0.0.1:5000"},
        {"host": "localhost"},
        {"host": "[::1]:5000"},
        {"host": "127.0.0.1", "origin": "http://127.0.0.1:5000"},
        {"host": "127.0.0.1", "origin": "tauri://localhost"},
        {"host": "127.0.0.1", "origin": "http://tauri.localhost:5000"},
        # Cliente local sin Origin (SDK, curl): el host ya dice que es loopback.
        {"host": "127.0.0.1"},
    ],
)
def test_un_cliente_propio_pasa_la_guardia_de_host_y_origen(cabeceras):
    respuesta = _app_guardiada().get("/http", headers=cabeceras)
    assert respuesta.status_code == 200
    assert respuesta.text.startswith("http ")


@pytest.mark.parametrize(
    "cabeceras",
    [
        {"host": "evil.example"},
        {"host": "evil.example:5000"},
        {"host": "10.0.0.8"},
        {"host": "127.0.0.1", "origin": "https://evil.example"},
        {"host": "127.0.0.1", "origin": "http://localhost.evil.example"},
        {"host": "127.0.0.1", "origin": "null"},
        {"host": "127.0.0.1:5001"},  # el puerto no es el esperado
    ],
)
def test_un_cliente_ajeno_no_pasa_ni_con_host_de_loopback(cabeceras):
    assert (
        _app_guardiada(puerto=5000).get("/http", headers=cabeceras).status_code == 403
    )


def test_el_puerto_esperado_es_el_del_servidor():
    assert (
        _app_guardiada(puerto=5000)
        .get("/http", headers={"host": "127.0.0.1:5000"})
        .status_code
        == 200
    )
    assert (
        _app_guardiada(puerto=5000)
        .get("/http", headers={"host": "127.0.0.1:5001"})
        .status_code
        == 403
    )
    # Sin puerto pasado al middleware (app de pruebas), el de la propia
    # conexion es el esperado.
    assert (
        _app_guardiada(puerto=None)
        .get("/http", headers={"host": "127.0.0.1:5000"})
        .status_code
        == 200
    )
    assert (
        _app_guardiada(puerto=None)
        .get("/http", headers={"host": "127.0.0.1:5001"})
        .status_code
        == 403
    )


def test_la_guardia_cubre_el_apreton_de_manos_del_socket():
    cliente = _app_guardiada()
    with cliente.websocket_connect("/sockets/x", headers={"host": "127.0.0.1"}) as ws:
        assert ws.receive_text() == "hola"
    # Un origen de Tauri tambien es propio en el apreton de manos.
    with cliente.websocket_connect(
        "/sockets/x",
        headers={"host": "127.0.0.1", "origin": "tauri://localhost"},
    ) as ws:
        assert ws.receive_text() == "hola"


@pytest.mark.parametrize(
    "cabeceras",
    [
        {"host": "evil.example"},
        {"host": "127.0.0.1", "origin": "https://evil.example"},
        {"host": "127.0.0.1", "origin": "null"},
    ],
)
def test_el_socket_con_host_u_origen_ajeno_se_rechaza_sin_aceptar(cabeceras):
    cliente = _app_guardiada()
    with (
        pytest.raises(WebSocketDisconnect) as caida,
        cliente.websocket_connect("/sockets/x", headers=cabeceras),
    ):
        pass
    assert caida.value.code == CIERRE_CLIENTE_AJENO


def test_la_guardia_solo_mira_http_y_websocket():
    # El lifespan y lo demas pasan sin cabeceras que mirar.
    import anyio

    vistos: list[str] = []

    async def app(scope, receive, send):
        vistos.append(scope["type"])

    guard = HostOriginGuard(app)

    async def receive():
        return {"type": "lifespan.startup"}

    async def send(mensaje):
        return None

    async def principal():
        await guard({"type": "lifespan"}, receive, send)

    anyio.run(principal)
    assert vistos == ["lifespan"]


def _registro(ruta: str) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.error",
        logging.INFO,
        __file__,
        1,
        '%s - "WebSocket %s" [accepted]',
        ("127.0.0.1:5000", ruta),
        None,
    )


def test_el_filtro_de_logs_redacta_la_clave_y_conserva_el_resto():
    registro = _registro("/sockets/events/x?session_api_key=SECRETO&resend_mode=all")
    assert RedactaClaveDeSesion().filter(registro) is True
    mensaje = registro.getMessage()
    assert "SECRETO" not in mensaje
    assert "session_api_key=<redactado>" in mensaje
    assert "&resend_mode=all" in mensaje
    assert mensaje.startswith('127.0.0.1:5000 - "WebSocket /sockets/events/x?')


def test_el_filtro_de_logs_deja_intacto_lo_que_no_lleva_clave():
    registro = _registro("/sockets/events/x?resend_mode=all")
    antes = (registro.msg, registro.args)
    assert RedactaClaveDeSesion().filter(registro) is True
    assert (registro.msg, registro.args) == antes


def test_el_filtro_de_logs_no_rompe_el_formato_del_access_log_de_uvicorn():
    # AccessFormatter desempaqueta record.args como una tupla de cinco: el filtro
    # tiene que tapar la clave dentro de los argumentos, sin aplastarlos en el texto.
    from uvicorn.logging import AccessFormatter

    registro = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/api/x?session_api_key=SECRETO&a=1", "1.1", 200),
        None,
    )
    assert RedactaClaveDeSesion().filter(registro) is True
    formato = AccessFormatter(
        '%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False
    )
    linea = formato.format(registro)
    assert "SECRETO" not in linea
    assert "GET /api/x?session_api_key=<redactado>&a=1 HTTP/1.1" in linea


def test_instalar_el_filtro_es_idempotente_y_cubre_los_dos_loggers_de_uvicorn():
    nombres = ("uvicorn.error", "uvicorn.access")
    loggers = [logging.getLogger(n) for n in nombres]
    previos = [list(log.filters) for log in loggers]
    try:
        instalar_filtro_de_logs()
        instalar_filtro_de_logs()
        for log in loggers:
            propios = [f for f in log.filters if isinstance(f, RedactaClaveDeSesion)]
            assert len(propios) == 1
    finally:
        for log, filtros in zip(loggers, previos, strict=True):
            log.filters[:] = filtros
