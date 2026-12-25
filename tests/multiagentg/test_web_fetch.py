"""The web tool reads a page, and refuses what it must not reach (P-117).

Nothing here goes out to the internet: a local HTTP server plays the web, and
every test that uses it says so. To prove that a PUBLIC address is the one being
read —and not the local server by accident— the DNS of the process is replaced
(`tests.multiagentg.destinos_falsos.resolver_nombres`) and only the connections
to that public address are sent to the local server: the destination check sees
the internet, the bytes come from this machine, nothing leaves it. It is the same
seam the destination tests of the brain probe already use.

What is checked: that a page comes back as text, that it is cut at the size cap,
that a deadline stops a server that never finishes answering, that no credential
travels in the request, and that the loopback and the link-local addresses are
refused WITHOUT opening a connection.
"""

import contextlib
import socket
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.web import fetch
from multiagentg.infrastructure.web.fetch import FetchError, read
from tests.multiagentg.destinos_falsos import (
    PUBLICO,
    RESPUESTAS_QUE_CAMBIAN,
    resolver_nombres,
    resolver_por_turnos,
    sin_salida,
)

#: A page with everything the reader has to keep and everything it has to drop.
PAGE = (
    "<html><head><title>Documento</title></head><body>"
    "<h1>CONTENIDO-DE-LA-PAGINA</h1>"
    "<p>Texto de la pagina con <b>negrita</b> y "
    '<a href="/otra">un enlace</a>.</p>'
    "<ul><li>primero</li><li>segundo</li></ul>"
    "<script>secreto()</script>"
    "</body></html>"
)

#: How long a server that never finishes its answer holds the connection open.
#: It is far above any deadline the tests use, so the read is always the one that
#: gives up first.
DRIP_S = 30.0

#: A page whose whole content is a script: there is no text of the page in it.
EMPTY_PAGE = "<html><body><script>solo()</script></body></html>"


@pytest.fixture
def connections(monkeypatch):
    """Records every attempt to open a socket and makes it fail: nothing goes out."""
    return sin_salida(monkeypatch)


@contextlib.contextmanager
def fake_web(
    monkeypatch: pytest.MonkeyPatch, *, drip: bool = False
) -> Iterator[tuple[list[str | None], list[str], int]]:
    """A local HTTP server that plays the web: it yields the credentials it
    received, the paths asked of it and its port. With `drip`, it answers the
    headers and then holds the body, which is a page that never finishes
    arriving."""

    received: list[str | None] = []
    paths: list[str] = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.headers.get("Authorization"))
            paths.append(self.path)
            if self.path == "/404":
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == "/302":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = EMPTY_PAGE.encode() if self.path == "/vacia" else PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if drip:
                time.sleep(DRIP_S)
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield received, paths, server.server_port
    finally:
        server.shutdown()
        server.server_close()


@contextlib.contextmanager
def public_page(
    monkeypatch: pytest.MonkeyPatch, *, drip: bool = False
) -> Iterator[tuple[list[str | None], list[str]]]:
    """The local server above, reached by a name that resolves to a public
    address: the page is read from this machine and the destination that was
    validated is a public one."""
    with fake_web(monkeypatch, drip=drip) as (received, paths, port):
        resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
        real = socket.create_connection

        def to_the_page(address, *args, **kwargs):
            if address[0] == PUBLICO:
                return real(("127.0.0.1", port), *args, **kwargs)
            return real(address, *args, **kwargs)

        monkeypatch.setattr(socket, "create_connection", to_the_page)
        yield received, paths


# --- The page comes back as text -----------------------------------------------


def test_an_html_page_is_read_as_text(monkeypatch):
    with public_page(monkeypatch) as (_, paths):
        page = read("http://pagina.test/")
    assert page.status == 200
    assert page.truncated is False
    assert "# CONTENIDO-DE-LA-PAGINA" in page.text
    assert "Texto de la pagina con negrita y [un enlace](/otra)." in page.text
    assert "- primero" in page.text and "- segundo" in page.text
    # What is not text of the page does not get in.
    assert "secreto()" not in page.text
    assert "<h1>" not in page.text
    assert paths == ["/"]


def test_the_html_format_returns_the_page_as_it_came(monkeypatch):
    with public_page(monkeypatch):
        page = read("http://pagina.test/", format="html")
    assert "<h1>CONTENIDO-DE-LA-PAGINA</h1>" in page.text


def test_the_format_name_does_not_care_about_case(monkeypatch):
    with public_page(monkeypatch):
        page = read("http://pagina.test/", format=" MarkDown ")
    assert "# CONTENIDO-DE-LA-PAGINA" in page.text


def test_the_page_is_cut_at_the_cap_and_says_so(monkeypatch):
    with public_page(monkeypatch):
        page = read("http://pagina.test/", max_bytes=40)
    assert page.truncated is True
    assert len(page.text) < len(PAGE)


def test_a_page_without_text_says_so(monkeypatch):
    with public_page(monkeypatch):
        page = read("http://pagina.test/vacia")
    assert page.status == 200
    assert page.text == ""
    assert fetch.to_text(EMPTY_PAGE) == ""


def test_the_deadline_cuts_a_page_that_never_ends(monkeypatch):
    with (
        public_page(monkeypatch, drip=True),
        pytest.raises(FetchError, match="deadline reached"),
    ):
        read("http://pagina.test/", timeout_s=0.5)


# --- What the request carries --------------------------------------------------


def test_the_request_carries_no_credential(monkeypatch):
    with public_page(monkeypatch) as (received, _):
        monkeypatch.setenv("TAVILY_API_KEY", "clave-del-entorno")
        monkeypatch.setenv("OPENAI_API_KEY", "otra-clave")
        read("http://pagina.test/")
    # No identifying header goes out with the request.
    assert received == [None]


def test_a_404_and_a_302_are_said_clearly(monkeypatch):
    with public_page(monkeypatch) as (_, paths):
        with pytest.raises(FetchError, match="answered 404"):
            read("http://pagina.test/404")
        # A redirect hands the request to whoever it says: it is not followed, and
        # the forbidden address it pointed at is not touched.
        with pytest.raises(FetchError, match="redirects are not followed"):
            read("http://pagina.test/302")
    assert paths == ["/404", "/302"]


# --- What it refuses -----------------------------------------------------------


def test_only_http_and_https(connections):
    for scheme in ("file:///etc/passwd", "ftp://servidor/", "gopher://x/"):
        with pytest.raises(FetchError, match="unsupported scheme"):
            read(scheme)
    with pytest.raises(FetchError, match="the page URL is missing"):
        read("   ")
    assert connections == []


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/",
        "http://127.5.4.3/",
        "http://[::1]:8080/",
        "http://localhost:8080/",
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.0.1/",
        "https://169.254.169.254/",
        "http://[fe80::1]/",
        "http://[::ffff:169.254.169.254]/",
        # Spelled so that only the client that connects reads the address.
        "http://%31%32%37.0.0.1/",
        "http://127.0.0.1%3A8080/",
        "http://127.0.0.1:+80/",
        "http://127.0.0.1:8_0/",
        "http://%5B127.0.0.1%5D/",
        "http://%31%36%39.254.169.254/latest/meta-data",
        "http://127.0.0.1:80%20/",
        # "This host": on Linux and macOS a connection to it reaches this machine.
        "http://0.0.0.0:8080/",
        "http://[::]:8080/",
        # IPv6 forms that carry an IPv4 address: NAT64, 6to4 and compatible.
        "http://[64:ff9b::7f00:1]/",
        "http://[64:ff9b::a9fe:a9fe]/",
        "http://[2002:7f00:1::]/",
        "http://[2002:a9fe:a9fe::]/",
        "http://[::127.0.0.1]/",
        "http://[::169.254.169.254]/",
    ],
)
def test_loopback_and_link_local_are_refused_without_a_connection(url, connections):
    """The refusal is worth what it proves: not one socket was opened.

    Nothing is listening on those addresses here, so what refuses the read is the
    destination check and not a connection that fails on its own.
    """
    with pytest.raises(FetchError) as reason:
        read(url)
    assert "destino no permitido" in str(reason.value)
    assert connections == []


def test_the_loopback_is_refused_with_a_page_actually_served_there(
    monkeypatch, connections
):
    """The same refusal with a page really being served on that port: it is not
    that nothing answers there, it is that the agent does not go there."""
    with (
        fake_web(monkeypatch) as (_, paths, port),
        pytest.raises(FetchError, match="loopback"),
    ):
        read(f"http://127.0.0.1:{port}/")
    assert paths == []
    assert connections == []


def test_a_name_that_points_at_the_loopback_is_refused_the_same(
    monkeypatch, connections
):
    resolver_nombres(monkeypatch, {"local.test": ["127.0.0.1"]})
    with pytest.raises(FetchError, match="loopback"):
        read("http://local.test/")
    assert connections == []


def test_one_forbidden_address_among_the_hosts_is_enough(monkeypatch, connections):
    resolver_nombres(monkeypatch, {"mixto.test": [PUBLICO, "169.254.169.254"]})
    with pytest.raises(FetchError, match="enlace local"):
        read("http://mixto.test/")
    assert connections == []


def test_a_name_that_does_not_resolve_opens_no_connection(monkeypatch, connections):
    resolver_nombres(monkeypatch, {})
    with pytest.raises(FetchError):
        read("http://no-existe.test/")
    assert connections == []


def test_the_brain_probe_still_goes_to_the_loopback():
    """The same addresses are NOT refused to the brain probe: Ollama on this
    machine is its normal case. One place decides per address, with two lists —
    not two validations saying different things."""
    from multiagentg.infrastructure.brain_health.destinos import motivo_de_bloqueo

    assert motivo_de_bloqueo("http://127.0.0.1:11434/v1") == ""
    assert motivo_de_bloqueo("http://169.254.169.254/v1") != ""
    assert motivo_de_bloqueo("http://%31%36%39.254.169.254/v1") != ""
    assert motivo_de_bloqueo("http://169.254.169.254:+80/v1") != ""
    assert motivo_de_bloqueo("http://[64:ff9b::a9fe:a9fe]/v1") != ""


def test_a_public_ipv4_carried_in_ipv6_is_still_reached():
    assert destinos.motivo_de_bloqueo_web("http://[64:ff9b::5db8:d822]/") == ""
    assert destinos.motivo_de_bloqueo_web("http://[2002:5db8:d822::]/") == ""


def test_the_refusal_claims_no_more_than_the_gate_does():
    """A private network address is reached, so no refusal may say that only
    public ones are."""
    assert destinos.motivo_de_bloqueo_web("http://192.168.1.10/") == ""
    assert "públicas" not in destinos.motivo_de_bloqueo_web("http://127.0.0.1/")


# --- The address connected to is the one that was checked ----------------------


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("case", RESPUESTAS_QUE_CAMBIAN)
def test_a_name_that_answers_differently_on_connecting_is_not_reached(
    monkeypatch, connections, case, scheme
):
    monkeypatch.setenv("NO_PROXY", "*")
    resolver_por_turnos(monkeypatch, *RESPUESTAS_QUE_CAMBIAN[case])
    with pytest.raises(FetchError, match="destino no permitido"):
        read(f"{scheme}://hostil.test/")
    assert connections == []


def test_a_proxy_of_the_environment_on_this_machine_is_still_used(monkeypatch):
    resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
    monkeypatch.delenv("NO_PROXY", raising=False)
    with fake_web(monkeypatch) as (_, paths, port):
        monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{port}")
        page = read("http://pagina.test/")
    assert page.status == 200
    assert paths == ["http://pagina.test/"]


def test_https_through_a_proxy_on_this_machine_still_asks_it_for_a_tunnel(
    monkeypatch,
):
    resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
    monkeypatch.delenv("NO_PROXY", raising=False)
    asked: list[str] = []

    class Proxy(BaseHTTPRequestHandler):
        def do_CONNECT(self):
            asked.append(self.path)
            self.send_error(403)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("https_proxy", f"http://127.0.0.1:{server.server_port}")
        with pytest.raises(FetchError, match="did not answer"):
            read("https://pagina.test/")
    finally:
        server.shutdown()
        server.server_close()
    assert asked == ["pagina.test:443"]


def test_https_still_names_the_host_in_the_tls_handshake(monkeypatch):
    """The connection goes to the checked address; the certificate is still asked
    for, and checked against, the name."""
    monkeypatch.setenv("NO_PROXY", "*")
    resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
    hello: list[bytes] = []
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]

        def accept():
            peer, _ = listener.accept()
            with peer:
                hello.append(peer.recv(65536))

        thread = threading.Thread(target=accept, daemon=True)
        thread.start()
        real = socket.create_connection
        monkeypatch.setattr(
            socket,
            "create_connection",
            lambda address, *args, **kwargs: real(("127.0.0.1", port), *args, **kwargs),
        )
        with pytest.raises(FetchError):
            read("https://pagina.test/")
        thread.join(5)
    assert b"pagina.test" in hello[0]


# --- The name of the tool ------------------------------------------------------


def test_the_name_of_the_tool_and_its_formats():
    assert fetch.TOOL_NAME == "webfetch"
    assert fetch.FORMATS == ("markdown", "text", "html")


def test_a_format_that_does_not_exist_is_said_clearly(monkeypatch):
    with (
        public_page(monkeypatch),
        pytest.raises(FetchError, match="unsupported format"),
    ):
        read("http://pagina.test/", format="pdf")
