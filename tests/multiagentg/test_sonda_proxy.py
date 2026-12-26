"""The probe of `mag health` behind a proxy: the loopback exclusion and TLS (B-14).

The probe has no proxy setting of its own: it reads the environment, as urllib
does. Two consequences are measured here with real sockets on loopback, no
internet and no DNS of the outside:

- a destination of this machine is never handed to the proxy. It was before:
  with `HTTP_PROXY` on a port nobody listened on, the probe failed with
  "conexion rechazada" and the loopback server never saw the request, because
  urllib sent it to the proxy. The exclusion is decided by what the host
  resolves to, so a name that points at 127.0.0.1 counts too;
- a TLS endpoint the system store does not know verifies when `SSL_CERT_FILE`
  points at a bundle with its CA, which is the shape of a corporate
  TLS-inspecting proxy.

The opposite case is measured as well, so the exclusion cannot silently become
a blanket disable: a public destination still goes through the proxy.
"""

import contextlib
import ipaddress
import json
import socket
import ssl
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from multiagentg.infrastructure.brain_health import destinos, sonda
from tests.multiagentg.destinos_falsos import PUBLICO, resolver_nombres


def _proxy_en_puerto_cerrado(monkeypatch: pytest.MonkeyPatch) -> str:
    """HTTP_PROXY and HTTPS_PROXY on a loopback port nobody listens on.

    If the product handed a request to that proxy, the connection would be
    refused: the probe would report an unreachable brain instead of answering.
    NO_PROXY and ALL_PROXY are cleared, so the only proxy in play is this one.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sonda:
        sonda.bind(("127.0.0.1", 0))
        puerto = sonda.getsockname()[1]
    proxy = f"http://127.0.0.1:{puerto}"
    monkeypatch.setenv("HTTP_PROXY", proxy)
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    return proxy


@contextlib.contextmanager
def _servidor_que_anota(*, modelo: str = "m-1") -> Iterator[tuple[list[str], int]]:
    """An HTTP server on loopback that records the request line of every GET.

    What the request line says is the evidence: a direct request carries the
    origin form (`/v1/models`), one handed to a proxy carries the absolute URL
    of the destination. It answers the list of models either way.
    """
    vistas: list[str] = []

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            vistas.append(self.path)
            cuerpo = json.dumps({"data": [{"id": modelo}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args) -> None:
            return None

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        yield vistas, servidor.server_port
    finally:
        servidor.shutdown()
        servidor.server_close()
        hilo.join(timeout=5)


def _par() -> ec.EllipticCurvePrivateKey:
    """A fresh P-256 key: the pair the CA and the endpoint certificate sign."""
    return ec.generate_private_key(ec.SECP256R1())


def _nombre(texto: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, texto)])


def _certificar(
    emisora: ec.EllipticCurvePrivateKey,
    nombre_emisor: x509.Name,
    texto: str,
    clave: ec.EllipticCurvePublicKey,
    clave_emisora: ec.EllipticCurvePublicKey,
    *,
    ca: bool,
) -> x509.Certificate:
    """A certificate for 127.0.0.1, valid the day of the test, signed by `emisora`.

    The identifiers a chain needs are there: the subject key identifier of every
    certificate and the authority key identifier of the one the issuer signs,
    which is what makes a verifier accept the link.
    """
    ahora = datetime.now(UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(_nombre(texto))
        .issuer_name(nombre_emisor)
        .public_key(clave)
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - timedelta(days=1))
        .not_valid_after(ahora + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(clave), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(clave_emisora),
            critical=False,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=ca,
                crl_sign=ca,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(emisora, hashes.SHA256())
    )


@contextlib.contextmanager
def _endpoint_con_ca_privada(tmp_path: Path) -> Iterator[tuple[Path, list[str], int]]:
    """An HTTPS endpoint on loopback whose CA the system store does not know.

    A private CA signs the endpoint certificate on the spot and its bundle is
    written to `tmp_path`: the corporate case, where only `SSL_CERT_FILE`
    pointing at the bundle makes the endpoint verify.
    """
    clave_ca = _par()
    nombre_ca = _nombre("CA de pruebas")
    ca = _certificar(
        clave_ca,
        nombre_ca,
        "CA de pruebas",
        clave_ca.public_key(),
        clave_ca.public_key(),
        ca=True,
    )
    clave_hoja = _par()
    hoja = _certificar(
        clave_ca,
        nombre_ca,
        "127.0.0.1",
        clave_hoja.public_key(),
        clave_ca.public_key(),
        ca=False,
    )

    bundle = tmp_path / "corp-ca.pem"
    bundle.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert = tmp_path / "endpoint.crt.pem"
    cert.write_bytes(hoja.public_bytes(serialization.Encoding.PEM))
    clave = tmp_path / "endpoint.key.pem"
    clave.write_bytes(
        clave_hoja.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )

    vistas: list[str] = []

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            vistas.append(self.path)
            cuerpo = json.dumps({"data": [{"id": "m-tls"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args) -> None:
            return None

    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(certfile=str(cert), keyfile=str(clave))
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        yield bundle, vistas, servidor.server_port
    finally:
        servidor.shutdown()
        servidor.server_close()
        hilo.join(timeout=5)


def test_la_sonda_no_pasa_por_el_proxy_hacia_una_ip_de_loopback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A probe to 127.0.0.1 goes direct, with a proxy in the environment."""
    _proxy_en_puerto_cerrado(monkeypatch)
    with _servidor_que_anota() as (vistas, puerto):
        resultado = sonda.SondaHttp().probar(f"http://127.0.0.1:{puerto}/v1", None, 5.0)
    assert resultado.alcanzable, resultado.error
    assert resultado.modelos == ("m-1",)
    assert vistas == ["/v1/models"], "the request must arrive direct, not via a proxy"


def test_la_sonda_no_pasa_por_el_proxy_hacia_el_nombre_localhost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The name that means this machine is excluded the same way as the address."""
    _proxy_en_puerto_cerrado(monkeypatch)
    with _servidor_que_anota() as (vistas, puerto):
        resultado = sonda.SondaHttp().probar(f"http://localhost:{puerto}/v1", None, 5.0)
    assert resultado.alcanzable, resultado.error
    assert vistas == ["/v1/models"]


def test_el_loopback_de_la_sonda_se_decide_por_la_resolucion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exclusion follows what the host resolves to, not the text of the URL.

    A name that points at this machine is excluded like `127.0.0.1` is, through
    the same resolution the connection will use.
    """
    resolver_nombres(monkeypatch, {"cerebro.local.test": ["127.0.0.1"]})
    assert destinos.es_loopback(destinos.direcciones("http://cerebro.local.test/v1"))
    assert not destinos.es_loopback(
        destinos.direcciones("http://cerebro.publico.test/v1")
    )


def test_un_destino_publico_si_sale_por_el_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exclusion is loopback-only: a public destination still uses the proxy.

    The name resolves to a public address through the DNS seam, so nothing
    leaves the machine, and the request line that arrives proves the route: a
    proxy receives the absolute URL of the destination.
    """
    resolver_nombres(monkeypatch, {"cerebro.ejemplo.test": [PUBLICO]})
    with _servidor_que_anota(modelo="m-proxy") as (vistas, puerto):
        proxy = f"http://127.0.0.1:{puerto}"
        monkeypatch.setenv("HTTP_PROXY", proxy)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("ALL_PROXY", raising=False)
        resultado = sonda.SondaHttp().probar(
            "http://cerebro.ejemplo.test/v1", None, 5.0
        )
    assert resultado.alcanzable, resultado.error
    assert resultado.modelos == ("m-proxy",)
    assert vistas == ["http://cerebro.ejemplo.test/v1/models"]


def test_un_endpoint_con_ca_privada_verifica_con_la_variable_documentada(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A private-CA endpoint verifies when SSL_CERT_FILE points at its bundle.

    The same request without the variable fails verification: that is what a
    corporate TLS-inspecting proxy looks like from here, and it is why the
    variable is documented instead of left to chance.
    """
    with _endpoint_con_ca_privada(tmp_path) as (bundle, vistas, puerto):
        sin_bundle = sonda.SondaHttp().probar(
            f"https://127.0.0.1:{puerto}/v1", None, 5.0
        )
        assert not sin_bundle.alcanzable
        assert sin_bundle.error

        monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
        con_bundle = sonda.SondaHttp().probar(
            f"https://127.0.0.1:{puerto}/v1", None, 5.0
        )
    assert con_bundle.alcanzable, con_bundle.error
    assert con_bundle.modelos == ("m-tls",)
    assert vistas == ["/v1/models"], "only the verified request reached the endpoint"


def test_a_name_only_the_proxy_resolves_still_goes_through_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe pins the addresses of a direct connection only: through a proxy
    the connection is the proxy's, and the proxy resolves the name."""
    resolver_nombres(monkeypatch, {})
    with _servidor_que_anota(modelo="m-proxy") as (vistas, puerto):
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{puerto}")
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("ALL_PROXY", raising=False)
        resultado = sonda.SondaHttp().probar(
            "http://cerebro.interno.test/v1", None, 5.0
        )
    assert resultado.alcanzable, resultado.error
    assert vistas == ["http://cerebro.interno.test/v1/models"]
