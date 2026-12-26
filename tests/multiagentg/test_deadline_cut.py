"""The cut of a deadline releases the thread blocked on its socket.

Every socket here has a timeout of a minute, so a reader that ends within a few
seconds of `cortar` was ended by the cut and by nothing else. The servers are
real ones on loopback: what wakes a blocked read is up to the operating system
(Linux needs the shutdown, Windows the close of the handle) and to who owns the
handle (TLS takes it away from the socket that connected).
"""

import datetime
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from multiagentg.infrastructure.brain_health import sonda

#: The budget of the deadline, and so the timeout of every socket it opens.
BUDGET_S = 60.0

#: What a released reader is given to finish.
RELEASE_S = 5.0


def _self_signed(folder: Path) -> Path:
    """A certificate for 127.0.0.1 and its key, in one PEM file."""
    key = ec.generate_private_key(ec.SECP384R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.UTC)
    address = x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([address]), critical=False)
        .sign(key, hashes.SHA384())
    )
    pem = folder / "loopback.pem"
    pem.write_bytes(
        certificate.public_bytes(serialization.Encoding.PEM)
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return pem


class Stalled:
    """A loopback server that stops answering at one stage of the exchange."""

    def __init__(self, stage: str, pem: Path | None) -> None:
        self.stage = stage
        self.pem = pem
        self.reached = threading.Event()
        self.release = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        scheme = "http" if pem is None else "https"
        self.url = f"{scheme}://127.0.0.1:{self.listener.getsockname()[1]}/"
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        connection, _ = self.listener.accept()
        with connection:
            if self.stage == "handshake":
                connection.recv(1)
                self._stall()
            elif self.pem is None:
                self._answer(connection)
            else:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(self.pem)
                with context.wrap_socket(connection, server_side=True) as secure:
                    self._answer(secure)

    def _answer(self, connection: socket.socket) -> None:
        connection.recv(65536)
        if self.stage == "body":
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nx")
        self._stall()

    def _stall(self) -> None:
        self.reached.set()
        self.release.wait(BUDGET_S)

    def close(self) -> None:
        self.release.set()
        self.thread.join(RELEASE_S)
        self.listener.close()


@pytest.fixture
def stalled(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Stalled]:
    tls, stage = request.param
    pem = None
    if tls:
        pem = _self_signed(tmp_path)
        monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    server = Stalled(stage, pem)
    try:
        yield server
    finally:
        server.close()


@pytest.mark.parametrize(
    "stalled",
    [
        (False, "headers"),
        (False, "body"),
        (True, "handshake"),
        (True, "headers"),
        (True, "body"),
    ],
    indirect=True,
    ids=["http-headers", "http-body", "tls-handshake", "tls-headers", "tls-body"],
)
def test_the_cut_releases_the_blocked_reader(stalled: Stalled) -> None:
    deadline = sonda._Plazo(BUDGET_S)
    ended: list[object] = []

    def read() -> None:
        try:
            opener = sonda._abridor(deadline, sin_proxy=True)
            with opener.open(stalled.url, timeout=BUDGET_S) as response:
                ended.append(sonda._leer_acotado(response, 1000, deadline))
        except Exception as exc:
            ended.append(exc)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    assert stalled.reached.wait(RELEASE_S), ended
    # Time for the reader to go from what it sent or received into the next read.
    time.sleep(0.2)
    assert reader.is_alive(), ended

    deadline.cortar()
    reader.join(RELEASE_S)

    assert not reader.is_alive()


def test_cutting_a_socket_already_closed_touches_no_other_one() -> None:
    """The cut closes a handle: never one the system has since given to another."""
    deadline = sonda._Plazo(BUDGET_S)
    first, peer = socket.socketpair()
    with peer:
        deadline.registrar(first)
        first.close()
        left, right = socket.socketpair()
        with left, right:
            deadline.cortar()
            left.sendall(b"x")
            assert right.recv(1) == b"x"
