"""El descubrimiento de modelos no sale a destinos peligrosos (P-055).

`discovery.vivo` admitía cualquier host de la `base_url` que escribe el usuario
(o que manda quien tenga el token): entre ellos la IP de metadatos de la nube,
`169.254.169.254`, que entrega credenciales a quien le pregunta desde dentro de
la máquina. El loopback y la red local siguen permitidos: Ollama en la misma
máquina o en otra del LAN es el caso normal.

Los nombres de host se resuelven con la costura `discovery._resolver`; las
direcciones escritas como número (IPv4, IPv6, decimal) se resuelven de verdad.
"""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.brain_discovery import discovery
from multiagentg.presentation import cli

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}

METADATOS = [
    "http://169.254.169.254/latest/meta-data",
    "http://169.254.169.254:80/v1",
    "http://169.254.0.1:8080/v1",
    "https://169.254.169.254/v1",
    "http://[fe80::1]:11434/v1",
    "http://[fd00:ec2::254]/v1",
    "http://[::ffff:169.254.169.254]/v1",
    # El mismo destino escrito como un único número (los navegadores y el
    # resolvedor de Linux y Windows lo aceptan): lo que se comprueba es lo que el
    # sistema resolvería al conectar, no el texto de la URL.
    "http://2852039166/v1",
]


@pytest.fixture
def conexiones(monkeypatch):
    """Anota cada intento de abrir un socket y lo hace fallar: nada sale."""
    intentos: list[tuple] = []

    def sin_salida(direccion, *args, **kwargs):
        intentos.append(direccion)
        raise OSError("el test no deja salir nada")

    monkeypatch.setattr(socket, "create_connection", sin_salida)
    return intentos


def _resuelve(monkeypatch, nombres: dict[str, list[str]]):
    def resolver(host, puerto):
        if host not in nombres:
            raise socket.gaierror(f"sin resolver: {host}")
        return nombres[host]

    monkeypatch.setattr(discovery, "_resolver", resolver)


@pytest.mark.parametrize("url", METADATOS)
def test_vivo_no_abre_ninguna_conexion_a_direcciones_de_enlace_local(url, conexiones):
    assert discovery.vivo(url, api_key="secreta") == []
    assert conexiones == []


@pytest.mark.parametrize("url", METADATOS)
def test_el_motivo_de_bloqueo_nombra_la_causa(url):
    motivo = discovery.motivo_de_bloqueo(url)
    assert "enlace local" in motivo
    assert "metadatos" in motivo


def test_un_nombre_que_resuelve_a_metadatos_tampoco_sale(monkeypatch, conexiones):
    _resuelve(monkeypatch, {"metadatos.test": ["169.254.169.254"]})
    assert discovery.vivo("http://metadatos.test/v1", api_key="secreta") == []
    assert conexiones == []


def test_basta_una_direccion_de_enlace_local_entre_varias(monkeypatch, conexiones):
    _resuelve(monkeypatch, {"doble.test": ["93.184.216.34", "169.254.169.254"]})
    assert "enlace local" in discovery.motivo_de_bloqueo("http://doble.test/v1")
    assert discovery.vivo("http://doble.test/v1") == []
    assert conexiones == []


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434/v1",
        "http://[::1]:11434/v1",
        "http://192.168.1.50:11434/v1",
        "http://10.0.0.5:11434/v1",
        "http://172.16.3.4/v1",
        # Tailscale y otras redes superpuestas: no son globales ni enlace local.
        "http://100.64.0.7:11434/v1",
        "https://169.253.1.1/v1",
    ],
)
def test_el_loopback_y_la_red_local_no_se_bloquean(url):
    assert discovery.motivo_de_bloqueo(url) == ""


def test_un_nombre_publico_y_uno_que_no_resuelve_no_se_bloquean(monkeypatch):
    _resuelve(monkeypatch, {"api.ejemplo.test": ["93.184.216.34"]})
    assert discovery.motivo_de_bloqueo("https://api.ejemplo.test/v1") == ""
    assert discovery.motivo_de_bloqueo("https://no-resuelve.test/v1") == ""


def test_vivo_sigue_listando_modelos_en_el_loopback():
    class Modelos(BaseHTTPRequestHandler):
        def do_GET(self):
            cuerpo = json.dumps({"data": [{"id": "m-x"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Modelos)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_port}/v1"
        assert discovery.vivo(url, api_key="k") == ["m-x"]
    finally:
        servidor.shutdown()
        servidor.server_close()


# --- POST /api/brains/connect -------------------------------------------------


def _cliente(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))


@pytest.mark.parametrize("url", METADATOS[:1] + METADATOS[4:5])
def test_connect_a_metadatos_es_400_sin_salir_y_sin_crear_el_perfil(
    url, tmp_path, monkeypatch, conexiones
):
    cliente = _cliente(tmp_path, monkeypatch)
    respuesta = cliente.post(
        "/api/brains/connect",
        headers=HEADERS,
        json={"name": "ollama", "base_url": url, "kind": "local"},
    )
    assert respuesta.status_code == 400
    assert "enlace local" in respuesta.json()["detail"]
    assert conexiones == []
    assert not (tmp_path / "brains.toml").exists()


def test_connect_a_un_nombre_que_resuelve_a_metadatos_es_400(
    tmp_path, monkeypatch, conexiones
):
    cliente = _cliente(tmp_path, monkeypatch)
    _resuelve(monkeypatch, {"metadatos.test": ["169.254.169.254"]})
    respuesta = cliente.post(
        "/api/brains/connect",
        headers=HEADERS,
        json={"name": "x", "base_url": "http://metadatos.test/v1", "kind": "local"},
    )
    assert respuesta.status_code == 400
    assert conexiones == []


# --- mag brain connect --------------------------------------------------------


def test_la_cli_tampoco_conecta_a_metadatos(capsys, tmp_path, monkeypatch, conexiones):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    rc = cli.main(
        [
            "brain",
            "connect",
            "x",
            "--base-url",
            "http://169.254.169.254/v1",
            "--kind",
            "local",
        ]
    )
    salida = capsys.readouterr().out
    assert rc == 1
    assert "enlace local" in salida
    assert conexiones == []
    assert not (tmp_path / "brains.toml").exists()
