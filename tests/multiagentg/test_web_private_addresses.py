"""What is read from the web for the model goes to public addresses only.

Private, carrier-grade NAT, unique-local and metadata addresses are refused as
loopback and link-local are, at the three moments that count: before the request,
on every redirect and on the address the connection is about to reach. Only the
user's own list opens one (`test_private_destinations` says whose list it is).

Nothing leaves this machine: the DNS is the test's and a local server plays the
page, reached through the address each test names.
"""

import contextlib
import ipaddress
import json
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from multiagentg.domain.imagegen import ImageProvider
from multiagentg.domain.instrucciones import declaracion
from multiagentg.domain.private_destinations import KEY, PrivateDestinations
from multiagentg.domain.references import InvalidReference
from multiagentg.infrastructure.agent_server import (
    codemode_body,
    imagegen_body,
    instrucciones,
    references,
    websearch_route,
)
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.web import imagegen, providers
from multiagentg.infrastructure.web.fetch import FetchError, read
from tests.multiagentg.destinos_falsos import (
    PUBLICO,
    resolver_nombres,
    resolver_por_turnos,
    sin_salida,
)
from tests.multiagentg.plazos import PLAZO_HOLGADO_S

PRIVATE = {
    "private 10/8": "10.0.0.1",
    "private 172.16/12": "172.31.255.254",
    "private 192.168/16": "192.168.1.10",
    "carrier-grade NAT": "100.64.0.1",
    "unique local fc00": "fc00::1",
    "unique local fd00": "fd12:3456::1",
    "site local": "fec0::1",
    "benchmarking": "198.18.0.1",
    "documentation": "203.0.113.5",
    "multicast": "224.0.0.1",
    "multicast v6": "ff02::1",
    "reserved": "240.0.0.1",
    "broadcast": "255.255.255.255",
    "not allocated v6": "4000::1",
    "mapped": "::ffff:10.0.0.1",
    "nat64": "64:ff9b::10.0.0.1",
    "local nat64": "64:ff9b:1::10.0.0.1",
    "6to4": "2002:a00:1::",
    "isatap": "2606:2800:220:1:0:5efe:10.0.0.1",
}
METADATA = {
    "link local": "169.254.169.254",
    "alibaba": "100.100.100.200",
    "azure": "168.63.129.16",
    "oracle": "192.0.0.192",
    "aws v6": "fd00:ec2::254",
    "google v6": "fd20:ce::254",
    "azure in nat64": "64:ff9b::168.63.129.16",
}
PUBLIC = (
    PUBLICO,
    "172.32.0.1",
    "100.128.0.1",
    "192.169.0.1",
    "2606:2800:220:1::1",
    "64:ff9b::93.184.216.34",
)

#: Hosts that are an address, or this machine, without a DNS saying so. A resolver
#: of this machine may not read them, and a proxy may.
WRITTEN = {
    "decimal": "2130706433",
    "hexadecimal": "0x7f000001",
    "octal": "0177.0.0.1",
    "short": "127.1",
    "short private": "10.1",
    "mixed bases": "0xa.0.1",
    "octal or decimal": "010.0.0.1",
    "metadata in hexadecimal": "0xa9fea9fe",
    "final dot": "127.0.0.1.",
    "private with a final dot": "192.168.1.10.",
    "wide digits": "%EF%BC%91%EF%BC%90.0.0.1",
    "ideographic dots": "10%E3%80%820%E3%80%820%E3%80%821",
    "localhost with a final dot": "localhost.",
    "name under localhost": "app.localhost",
    "metadata by its name": "metadata.google.internal",
}


def host_of(address: str) -> str:
    return f"[{address}]" if ":" in address else address


def allowing(*entries: str) -> PrivateDestinations:
    return PrivateDestinations.from_dict({KEY: list(entries)})


@pytest.fixture
def connections(monkeypatch) -> list[tuple]:
    """Every connection asked for; none of them leaves, and no proxy is used."""
    monkeypatch.setenv("NO_PROXY", "*")
    return sin_salida(monkeypatch)


@pytest.fixture
def state(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "state"
    folder.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(folder))
    return folder


def write_list(state: Path, *entries: str) -> None:
    """The user's list, in a mode that fetches without asking: a fetch from inside
    a script cannot open a confirmation."""
    (state / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n'
        f"[web]\n{KEY} = {json.dumps(list(entries))}\n",
        encoding="utf-8",
    )


@contextlib.contextmanager
def page(routes: dict[str, tuple[int, str]]) -> Iterator[tuple[list[str], int]]:
    """A local server: `routes` maps a path to its status and its body, or its
    `Location` for a redirect. It yields the paths asked of it and its port."""
    asked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            status, value = routes[self.path]
            body = value.encode()
            self.send_response(status)
            if 300 <= status < 400:
                self.send_header("Location", value)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield asked, server.server_port
    finally:
        server.shutdown()
        server.server_close()


@contextlib.contextmanager
def played_by(
    monkeypatch, address: str, routes: dict[str, tuple[int, str]]
) -> Iterator[tuple[list[str], list[str]]]:
    """`page` answering at `address`. It yields the paths asked of it and every
    address a connection was asked for; the others do not leave."""
    monkeypatch.setenv("NO_PROXY", "*")
    reached: list[str] = []
    real = socket.create_connection
    with page(routes) as (asked, port):

        def connect(target, *args, **kwargs):
            reached.append(target[0])
            if target[0] != address:
                raise OSError("the test lets nothing out")
            return real(("127.0.0.1", port), *args, **kwargs)

        monkeypatch.setattr(socket, "create_connection", connect)
        yield asked, reached


def instruction(url: str) -> str:
    return instrucciones.texto_de(declaracion({"objetivo": url}), Path("."))


# --- The address, whatever its range -------------------------------------------


@pytest.mark.parametrize("kind", [*PRIVATE, *METADATA])
def test_an_address_that_is_not_public_is_refused_without_a_connection(
    kind, connections, state
):
    address = {**PRIVATE, **METADATA}[kind]
    url = f"http://{host_of(address)}/"
    with pytest.raises(FetchError, match="destino no permitido"):
        read(url)
    assert "destino no permitido" in instruction(url)
    with pytest.raises(InvalidReference, match="destino no permitido"):
        references._refuse_web_target(url)
    assert connections == []


@pytest.mark.parametrize("address", PUBLIC)
def test_a_public_address_is_still_reached(address):
    assert destinos.motivo_de_bloqueo_web(f"http://{host_of(address)}/") == ""


def test_the_refusal_says_how_the_user_allows_it():
    reason = destinos.motivo_de_bloqueo_web("http://192.168.1.10/")
    assert "192.168.1.10" in reason
    assert "[web] private_destinations" in reason


@pytest.mark.parametrize("address", ["10.0.0.1", "fd12::1", "100.100.100.200"])
def test_one_address_that_is_not_public_among_several_is_enough(
    monkeypatch, connections, address
):
    resolver_nombres(monkeypatch, {"mixed.test": [PUBLICO, address]})
    with pytest.raises(FetchError, match="destino no permitido"):
        read("http://mixed.test/")
    assert connections == []


@pytest.mark.parametrize("way", WRITTEN)
def test_an_address_written_another_way_is_refused_without_a_dns(
    way, monkeypatch, connections, state
):
    resolver_nombres(monkeypatch, {})
    url = f"http://{WRITTEN[way]}/"
    with pytest.raises(FetchError, match="destino no permitido"):
        read(url)
    assert "destino no permitido" in instruction(url)
    assert connections == []


def test_a_name_that_looks_like_a_number_is_only_a_name(monkeypatch):
    resolver_nombres(monkeypatch, {"10.example.test": [PUBLICO], "0xabc.test": []})
    for name in ("10.example.test", "0xabc.test", "1.2.3.4.5", "256.1.1.1", "cafe"):
        assert destinos.motivo_de_bloqueo_web(f"http://{name}/") == "", name


# --- Between the check and the connection --------------------------------------


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("address", ["10.0.0.1", "fd12::1", "100.64.0.1", PUBLICO])
def test_a_name_that_turns_private_on_connecting_is_not_reached(
    monkeypatch, connections, state, address, scheme
):
    """The last case turns private in one of its two addresses."""
    later = [PUBLICO, "192.168.1.10"] if address == PUBLICO else [address]
    url = f"{scheme}://hostile.test/"
    resolver_por_turnos(monkeypatch, [PUBLICO], later)
    with pytest.raises(FetchError, match="destino no permitido"):
        read(url)
    resolver_por_turnos(monkeypatch, [PUBLICO], later)
    assert "destino no permitido" in instruction(url)
    assert connections == []


# --- Every hop -----------------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        "http://192.168.1.10/secret",
        "//10.0.0.1/secret",
        "http://intranet.test/secret",
        "http://0xa000001/secret",
        "http://[fd12::1]/secret",
        "http://100.100.100.200/latest/meta-data",
    ],
)
def test_a_redirect_to_an_address_that_is_not_public_is_not_followed(
    monkeypatch, state, target
):
    resolver_nombres(
        monkeypatch, {"guide.test": [PUBLICO], "intranet.test": ["192.168.1.10"]}
    )
    with played_by(monkeypatch, PUBLICO, {"/": (302, target)}) as (asked, reached):
        text = instruction("http://guide.test/")
    assert "it redirects to a refused address" in text
    assert "destino no permitido" in text
    assert reached == [PUBLICO]
    assert asked == ["/"]


# --- Behind a proxy ------------------------------------------------------------


@pytest.fixture
def proxy(monkeypatch):
    """A proxy of the environment on this machine; it yields what it was asked."""
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    routes = {"http://unknown.test/": (200, "PAGE")}
    with page(routes) as (asked, port):
        monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{port}")
        yield asked


@pytest.mark.parametrize("way", WRITTEN)
def test_a_proxy_is_not_asked_for_an_address_however_it_is_written(
    way, monkeypatch, proxy
):
    """The proxy would read it: what this machine cannot resolve is judged by its
    text."""
    resolver_nombres(monkeypatch, {})
    with pytest.raises(FetchError, match="destino no permitido"):
        read(f"http://{WRITTEN[way]}/")
    assert proxy == []


def test_a_proxy_is_not_asked_for_a_name_that_is_private_here(monkeypatch, proxy):
    resolver_nombres(monkeypatch, {"intranet.test": ["192.168.1.10"]})
    with pytest.raises(FetchError, match="destino no permitido"):
        read("http://intranet.test/")
    assert proxy == []


def test_a_name_only_the_proxy_resolves_is_the_proxys_to_judge(monkeypatch, proxy):
    """The limit the guide states: nothing here knows what the proxy connects to."""
    resolver_nombres(monkeypatch, {})
    assert read("http://unknown.test/").text == "PAGE"
    assert proxy == ["http://unknown.test/"]


# --- What the user allows ------------------------------------------------------


@pytest.mark.parametrize(
    ("entry", "url", "address"),
    [
        ("192.168.1.0/24", "http://192.168.1.10/", "192.168.1.10"),
        ("nas.test", "http://nas.test/", "192.168.1.10"),
        ("nas.test", "http://NAS.test./", "192.168.1.10"),
        ("127.0.0.1", "http://127.0.0.1/", "127.0.0.1"),
        ("100.100.100.200", "http://100.100.100.200/", "100.100.100.200"),
    ],
)
def test_what_the_user_allows_is_read(monkeypatch, state, entry, url, address):
    spellings = ("nas.test", "nas.test.", "NAS.test.")
    resolver_nombres(monkeypatch, {name: ["192.168.1.10"] for name in spellings})
    with played_by(monkeypatch, address, {"/": (200, "PAGE")}) as (_, reached):
        with pytest.raises(FetchError, match="destino no permitido"):
            read(url)
        assert reached == []
        assert read(url, allowed=allowing(entry)).text == "PAGE"
        write_list(state, entry)
        assert instruction(url) == "PAGE"
        references._refuse_web_target(url)
        assert codemode_body._leer_pagina({"url": url}, None) == "PAGE"
    assert set(reached) == {address}


def test_an_allowed_name_that_turns_to_this_machine_is_not_reached(
    monkeypatch, connections
):
    for later in ("127.0.0.1", "169.254.169.254", "100.100.100.200"):
        resolver_por_turnos(monkeypatch, ["192.168.1.10"], [later])
        with pytest.raises(FetchError, match="destino no permitido"):
            read("http://nas.test/", allowed=allowing("nas.test"))
    assert connections == []


def test_a_wide_network_does_not_open_the_metadata(connections):
    wide = allowing("0.0.0.0/0", "::/0")
    for address in (*METADATA.values(), "127.0.0.1", "::1", "0.0.0.0"):
        url = f"http://{host_of(address)}/"
        assert destinos.motivo_de_bloqueo_web(url, wide), address
    assert destinos.motivo_de_bloqueo_web("http://10.0.0.1/", wide) == ""


def test_the_brain_probe_keeps_the_private_network():
    """A brain is the user's own choice: Ollama here, or on the LAN."""
    for url in ("http://127.0.0.1:11434/v1", "http://192.168.1.10/v1"):
        assert destinos.motivo_de_bloqueo(url) == ""


#: The agent's tool, over the vendored tree, in a process of its own.
TOOL = """
import socket, sys
from multiagentg.infrastructure.agent_server.agent_server import create_app

create_app(auth_token="t" * 32)
from multiagentg.infrastructure.agent_server import webfetch_tool

real = socket.create_connection


def connect(target, *args, **kwargs):
    if target[0] != "192.168.1.10":
        raise OSError("the test lets nothing out")
    return real(("127.0.0.1", int(sys.argv[1])), *args, **kwargs)


socket.create_connection = connect
action = webfetch_tool.WebbfetchAction(url="http://192.168.1.10/")
answer = webfetch_tool.WebbfetchExecutor()(action)
print("ANSWER", answer.is_error, answer.text)
"""


def test_the_tool_of_the_agent_reads_the_users_list(state):
    root = Path(__file__).resolve().parents[2]
    environ = {
        **os.environ,
        "MULTIAGENTG_HOME": str(state),
        "NO_PROXY": "*",
        "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root / "vendor")]),
    }
    answers = []
    with page({"/": (200, "PAGE")}) as (asked, port):
        for entries in ((), ("192.168.1.10",)):
            write_list(state, *entries)
            ran = subprocess.run(
                [sys.executable, "-c", TOOL, str(port)],
                env=environ,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=PLAZO_HOLGADO_S * 4,
            )
            lines = [x for x in ran.stdout.splitlines() if x.startswith("ANSWER")]
            assert lines, ran.stderr
            answers.append(lines[0])
    assert answers[0].startswith("ANSWER True") and "no permitido" in answers[0]
    assert answers[1] == "ANSWER False PAGE"
    assert asked == ["/"]


def test_the_tables_of_this_file_are_addresses():
    for address in (*PRIVATE.values(), *METADATA.values(), *PUBLIC):
        ipaddress.ip_address(address)


def test_the_search_reads_the_users_list(state, monkeypatch):
    write_list(state, "192.168.1.10")
    with (state / "prefs.toml").open("a", encoding="utf-8") as prefs:
        prefs.write('[websearch]\nenabled = true\nprovider = "exa"\n')
    own = replace(providers.PROVIDERS["exa"], endpoint="http://192.168.1.10/")
    monkeypatch.setitem(providers.PROVIDERS, "exa", own)
    monkeypatch.setattr(providers, "ask_of", lambda _: lambda query, key: [])

    assert websearch_route.buscar("q", None).provider == "exa"


def test_the_image_generation_reads_the_users_list(state, monkeypatch, tmp_path):
    write_list(state, "192.168.1.10")
    with (state / "prefs.toml").open("a", encoding="utf-8") as prefs:
        prefs.write('[image_gen]\nenabled = true\nprovider = "own"\n')
    own = ImageProvider("own", "Own", "http://192.168.1.10/", "OWN_KEY")
    monkeypatch.setitem(imagegen.PROVIDERS, "own", own)
    monkeypatch.setattr(
        imagegen_body,
        "ask_of",
        lambda _: lambda prompt, references, key: (b"png", "image/png"),
    )

    imagegen_body.generar("a cat", (), "cat.png", cwd=str(tmp_path))

    assert (tmp_path / "cat.png").read_bytes() == b"png"
