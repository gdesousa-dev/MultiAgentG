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
    ClavesDeSesion,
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
