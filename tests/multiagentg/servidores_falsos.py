"""Real servers on loopback for the tests of the agent's web reads.

TLS with a certificate made for the test, servers that drip, and the detour that
sends the connections to the public address of a test to one of them.
"""

import contextlib
import datetime
import socket
import ssl
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.multiagentg.destinos_falsos import PUBLICO
from tests.multiagentg.plazos import PLAZO_HOLGADO_S, RETENCION_S

#: One byte every this long: far under any socket timeout, so none of them trips.
GOTEO_S = 0.2
#: A drip ends by itself after this many bytes, which take as long as the server
#: holds a silence: a read that nothing cuts fails its test instead of hanging it.
GOTAS = int(RETENCION_S / GOTEO_S)

Atender = Callable[[socket.socket, threading.Event], None]


def certificado(carpeta: Path, nombre: str) -> Path:
    """A self-signed certificate for the DNS name `nombre`, with its key."""
    clave = ec.generate_private_key(ec.SECP384R1())
    sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombre)])
    ahora = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(sujeto)
        .issuer_name(sujeto)
        .public_key(clave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - datetime.timedelta(days=1))
        .not_valid_after(ahora + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(nombre)]), critical=False
        )
        .sign(clave, hashes.SHA384())
    )
    pem = carpeta / f"{nombre}.pem"
    pem.write_bytes(
        cert.public_bytes(serialization.Encoding.PEM)
        + clave.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return pem


@contextlib.contextmanager
def servidor(
    atender: Atender, *, pem: Path | None = None, sni: list[str] | None = None
) -> Iterator[int]:
    """Serves ONE connection with `atender`, over TLS when there is a `pem`. It
    yields the port; `sni` collects the names the client asked for."""
    escucha = socket.create_server(("127.0.0.1", 0))
    escucha.settimeout(PLAZO_HOLGADO_S)
    fin = threading.Event()

    def servir() -> None:
        # The client cuts, or refuses the certificate: that ends the exchange.
        with contextlib.suppress(OSError):
            conexion, _ = escucha.accept()
            conexion.settimeout(PLAZO_HOLGADO_S)
            with conexion:
                if pem is None:
                    atender(conexion, fin)
                    return
                contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                contexto.load_cert_chain(pem)
                if sni is not None:
                    contexto.sni_callback = lambda _s, nombre, _c: sni.append(
                        str(nombre)
                    )
                with contexto.wrap_socket(conexion, server_side=True) as segura:
                    atender(segura, fin)

    hilo = threading.Thread(target=servir, daemon=True)
    hilo.start()
    try:
        yield escucha.getsockname()[1]
    finally:
        fin.set()
        hilo.join(5)
        escucha.close()


def responder(pedidos: list[bytes], respuesta: bytes) -> Atender:
    """Notes what was asked and answers `respuesta`."""

    def atender(conexion: socket.socket, fin: threading.Event) -> None:
        pedidos.append(conexion.recv(65536))
        conexion.sendall(respuesta)

    return atender


def gotear(antes: bytes) -> Atender:
    """Reads the request, sends `antes` and then one byte at a time."""

    def atender(conexion: socket.socket, fin: threading.Event) -> None:
        conexion.recv(65536)
        conexion.sendall(antes)
        for _ in range(GOTAS):
            if fin.wait(GOTEO_S):
                return
            conexion.sendall(b"x")

    return atender


def callar(antes: bytes, callado: threading.Event) -> Atender:
    """Reads the request, sends `antes` and says nothing more."""

    def atender(conexion: socket.socket, fin: threading.Event) -> None:
        conexion.recv(65536)
        conexion.sendall(antes)
        callado.set()
        fin.wait(RETENCION_S)

    return atender


def desviar(monkeypatch: pytest.MonkeyPatch, puerto: int) -> None:
    """The connections to the public address of the tests reach `puerto` here."""
    real = socket.create_connection

    def hacia_el_local(direccion, *args, **kwargs):
        if direccion[0] == PUBLICO:
            direccion = ("127.0.0.1", puerto)
        return real(direccion, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", hacia_el_local)
