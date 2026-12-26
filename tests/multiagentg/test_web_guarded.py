"""What the two readers of the web share on the wire: the certificate they ask
for, the wall deadline of a whole read and what a redirect carries with it.

The readers are the agent's `webfetch` (`web.fetch`) and the URL of an
instruction; the servers are real ones on loopback.
"""

import base64
import socket
import threading
import time
from pathlib import Path

import pytest

from multiagentg.domain.instrucciones import declaracion
from multiagentg.infrastructure.agent_server import instrucciones
from multiagentg.infrastructure.brain_health import destinos, sonda
from multiagentg.infrastructure.web import guarded
from multiagentg.infrastructure.web.fetch import FetchError, read
from tests.multiagentg.destinos_falsos import PUBLICO, resolver_nombres
from tests.multiagentg.plazos import MARGEN_S, PLAZO_HOLGADO_S, RETENCION_S
from tests.multiagentg.servidores_falsos import (
    callar,
    certificado,
    desviar,
    gotear,
    responder,
    servidor,
)

#: The budget of a read in these tests, and what it may take in all: the budget
#: itself is what is measured, so the bound is it plus the margin of a loaded
#: machine, far under the time a server holds what it must not wait for.
PLAZO_S = 1.0
TOPE_S = PLAZO_S + MARGEN_S

PAGINA = b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nREGLAS"


def _con_webfetch(
    url: str, monkeypatch: pytest.MonkeyPatch, plazo_s: float = PLAZO_S
) -> str:
    try:
        return read(url, timeout_s=plazo_s).text
    except FetchError as e:
        return f"(refused: {e})"


def _con_instruccion(
    url: str, monkeypatch: pytest.MonkeyPatch, plazo_s: float = PLAZO_S
) -> str:
    monkeypatch.setattr(instrucciones, "TIMEOUT_S", plazo_s)
    return instrucciones.texto_de(declaracion({"objetivo": url}), Path("."))


LECTORES = {"webfetch": _con_webfetch, "instruccion": _con_instruccion}


@pytest.fixture
def red(monkeypatch):
    """`pagina.test` is a public host, and no proxy stands in between."""
    resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
    monkeypatch.setenv("NO_PROXY", "*")


@pytest.fixture
def presupuestos(monkeypatch) -> list[float]:
    """The seconds each read of the test was given by its reader."""
    dados: list[float] = []

    class Anotado(guarded.Deadline):
        def __init__(self, seconds: float) -> None:
            dados.append(seconds)
            super().__init__(seconds)

    monkeypatch.setattr(guarded, "Deadline", Anotado)
    return dados


# --- The certificate is the name's ---------------------------------------------


@pytest.mark.parametrize("lector", LECTORES)
def test_the_certificate_of_the_name_is_accepted(red, monkeypatch, tmp_path, lector):
    pem = certificado(tmp_path, "pagina.test")
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    sni: list[str] = []
    with servidor(responder([], PAGINA), pem=pem, sni=sni) as puerto:
        desviar(monkeypatch, puerto)
        texto = LECTORES[lector]("https://pagina.test/", monkeypatch, PLAZO_HOLGADO_S)
    assert texto == "REGLAS"
    assert sni == ["pagina.test"]


@pytest.mark.parametrize("lector", LECTORES)
def test_a_trusted_certificate_of_another_name_is_rejected(
    red, monkeypatch, tmp_path, lector
):
    """The connection goes to an address, and the certificate is still checked
    against the name: one that is trusted but is another's does not pass."""
    pem = certificado(tmp_path, "otra.test")
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    pedidos: list[bytes] = []
    with servidor(responder(pedidos, PAGINA), pem=pem) as puerto:
        desviar(monkeypatch, puerto)
        texto = LECTORES[lector]("https://pagina.test/", monkeypatch, PLAZO_HOLGADO_S)
    assert "REGLAS" not in texto and "CERTIFICATE_VERIFY_FAILED" in texto
    assert pedidos == []


# --- The deadline is for the whole read ----------------------------------------

#: A TLS record that says it is long, so that the handshake waits for all of it.
_APRETON = b"\x16\x03\x03\x40\x00"
_CABECERAS = b"HTTP/1.1 200 OK\r\nX-Goteo: "
_CUERPO = b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n"
GOTEOS = {
    "http-headers": ("http", _CABECERAS),
    "http-body": ("http", _CUERPO),
    "tls-handshake": ("https", _APRETON),
    "tls-headers": ("https", _CABECERAS),
    "tls-body": ("https", _CUERPO),
}


@pytest.mark.parametrize("etapa", GOTEOS)
@pytest.mark.parametrize("lector", LECTORES)
def test_a_server_that_drips_is_cut_at_the_deadline(
    red, presupuestos, monkeypatch, tmp_path, lector, etapa
):
    esquema, antes = GOTEOS[etapa]
    pem = None
    if esquema == "https" and etapa != "tls-handshake":
        pem = certificado(tmp_path, "pagina.test")
        monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    hilos = set(threading.enumerate())
    with servidor(gotear(antes), pem=pem) as puerto:
        desviar(monkeypatch, puerto)
        inicio = time.monotonic()
        texto = LECTORES[lector](f"{esquema}://pagina.test/", monkeypatch)
        tardanza = time.monotonic() - inicio
        lectores = [
            h
            for h in set(threading.enumerate()) - hilos
            if h.name in ("webfetch", "instruccion")
        ]
        # Inside the server's life, and the drip outlasts this wait: only the
        # cut can have ended a reader by then.
        for hilo in lectores:
            hilo.join(MARGEN_S)
        sin_soltar = [h for h in lectores if h.is_alive()]
    assert "deadline reached" in texto
    assert presupuestos == [PLAZO_S]
    assert tardanza < TOPE_S
    assert sin_soltar == [], "the cut did not release the reader"


@pytest.mark.parametrize("etapa", GOTEOS)
@pytest.mark.parametrize("lector", LECTORES)
def test_a_caller_that_wakes_late_still_says_the_deadline(
    red, monkeypatch, tmp_path, lector, etapa
):
    """A socket's timer and the wait for the reader end at about the same moment.
    On a loaded machine the waiting thread runs after the read has already failed
    by its socket: what ran out is still the budget."""
    esquema, antes = GOTEOS[etapa]
    pem = None
    if esquema == "https" and etapa != "tls-handshake":
        pem = certificado(tmp_path, "pagina.test")
        monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    esperar = threading.Thread.join

    def esperar_y_despertar_tarde(hilo, timeout=None):
        if hilo.name in ("webfetch", "instruccion"):
            time.sleep(PLAZO_S + 1.0)
        esperar(hilo, timeout)

    with servidor(callar(antes, threading.Event()), pem=pem) as puerto:
        desviar(monkeypatch, puerto)
        monkeypatch.setattr(threading.Thread, "join", esperar_y_despertar_tarde)
        texto = LECTORES[lector](f"{esquema}://pagina.test/", monkeypatch)
    assert "deadline reached" in texto


def test_a_socket_timer_cannot_beat_the_deadline(red, monkeypatch):
    """A socket's timeout is given past the deadline: Windows may fire a timer a
    few milliseconds early, and the deadline must be what ends the read."""
    dados: list[float] = []

    def anotar(direccion, *args, timeout: float, **kwargs):
        dados.append(timeout)
        raise OSError("nothing leaves")

    monkeypatch.setattr(socket, "create_connection", anotar)
    deadline = guarded.Deadline(60)
    with pytest.raises(OSError, match="nothing leaves"):
        guarded._connect(("pagina.test", 80), deadline, judged=True)
    assert dados[0] - deadline.restante() > 0.1


def test_a_timeout_before_the_deadline_is_said_in_english(red, monkeypatch):
    """The system gives up on a connection by itself, long before the budget."""

    def rendirse(direccion, *args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(socket, "create_connection", rendirse)
    with pytest.raises(FetchError, match="did not answer: the connection timed out"):
        read("http://pagina.test/")


@pytest.mark.parametrize("etapa", GOTEOS)
def test_the_cut_releases_a_reader_blocked_on_a_silent_server(
    red, monkeypatch, tmp_path, etapa
):
    """Every socket here is given `RETENCION_S`, and the server holds its silence
    as long: a reader that ends before that was ended by the cut. Windows does not
    wake a blocked read on a shutdown, and over TLS the handle is no longer the
    one of the socket that connected. Reaching the server is not what is measured:
    on a loaded machine a thread takes more than seconds to get there."""
    esquema, antes = GOTEOS[etapa]
    pem = None
    if esquema == "https" and etapa != "tls-handshake":
        pem = certificado(tmp_path, "pagina.test")
        monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    deadline = guarded.Deadline(RETENCION_S)
    callado = threading.Event()
    terminado: list[object] = []

    def leer() -> None:
        try:
            abridor = guarded.opener(deadline=deadline)
            url = f"{esquema}://pagina.test/"
            with abridor.open(url, timeout=RETENCION_S) as respuesta:
                terminado.append(sonda._leer_acotado(respuesta, 200000, deadline))
        except Exception as e:
            terminado.append(e)

    with servidor(callar(antes, callado), pem=pem) as puerto:
        desviar(monkeypatch, puerto)
        lector = threading.Thread(target=leer, daemon=True)
        lector.start()
        assert callado.wait(PLAZO_HOLGADO_S), terminado
        # Time for the reader to go from what it received into the next read.
        time.sleep(0.2)
        assert lector.is_alive(), terminado
        deadline.cortar()
        lector.join(MARGEN_S)
        assert not lector.is_alive()


def test_cutting_a_socket_already_closed_touches_no_other_one():
    """The cut closes a handle: never one the system has since given to another."""
    deadline = guarded.Deadline(60)
    primero, par = socket.socketpair()
    with par:
        deadline.registrar(primero)
        primero.close()
        izquierdo, derecho = socket.socketpair()
        with izquierdo, derecho:
            deadline.cortar()
            izquierdo.sendall(b"x")
            assert derecho.recv(1) == b"x"


@pytest.mark.parametrize("lector", LECTORES)
def test_a_dns_that_does_not_answer_is_inside_the_deadline(
    presupuestos, monkeypatch, lector
):
    suelto = threading.Event()

    def sin_respuesta(host, puerto):
        suelto.wait(RETENCION_S)
        return [PUBLICO]

    monkeypatch.setattr(destinos, "_resolver", sin_respuesta)
    monkeypatch.setenv("NO_PROXY", "*")
    inicio = time.monotonic()
    try:
        texto = LECTORES[lector]("http://pagina.test/", monkeypatch)
    finally:
        suelto.set()
    assert "deadline reached" in texto
    assert presupuestos == [PLAZO_S]
    assert time.monotonic() - inicio < TOPE_S


# --- What a redirect carries ---------------------------------------------------


@pytest.mark.parametrize("salto", ["https://directa.test/", "http://directa.test/"])
def test_the_credentials_of_the_proxy_do_not_follow_a_hop_without_it(
    monkeypatch, tmp_path, salto
):
    """`http_proxy` with a password: a redirect to another scheme, or to a host
    of `NO_PROXY`, goes straight to the server, which must not be told it."""
    resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO], "directa.test": [PUBLICO]})
    pem = certificado(tmp_path, "directa.test")
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    for nombre in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setenv("NO_PROXY", "directa.test")
    al_proxy: list[bytes] = []
    al_destino: list[bytes] = []
    redireccion = (
        f"HTTP/1.1 302 Found\r\nLocation: {salto}\r\nContent-Length: 0\r\n\r\n"
    ).encode()
    with (
        servidor(responder(al_proxy, redireccion)) as proxy,
        servidor(
            responder(al_destino, PAGINA),
            pem=pem if salto.startswith("https") else None,
        ) as destino,
    ):
        desviar(monkeypatch, destino)
        monkeypatch.setenv(
            "http_proxy", f"http://usuario:clave-de-prueba@127.0.0.1:{proxy}"
        )
        texto = _con_instruccion("http://pagina.test/", monkeypatch, PLAZO_HOLGADO_S)
    credencial = base64.b64encode(b"usuario:clave-de-prueba")
    assert texto == "REGLAS"
    assert credencial in al_proxy[0]
    assert credencial not in al_destino[0]
    assert b"proxy-authorization" not in al_destino[0].lower()
