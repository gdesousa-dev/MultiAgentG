"""El descubrimiento de modelos no sale a destinos peligrosos (P-055).

`discovery.vivo` admitía cualquier host de la `base_url` que escribe el usuario
(o que manda quien tenga el token): entre ellos la IP de metadatos de la nube,
`169.254.169.254`, que entrega credenciales a quien le pregunta desde dentro de
la máquina. El loopback y la red local siguen permitidos: Ollama en la misma
máquina o en otra del LAN es el caso normal.

Los nombres de host se resuelven con la costura `discovery._resolver`; las
direcciones escritas como número (IPv4, IPv6, decimal) se resuelven de verdad.
"""

import contextlib
import ipaddress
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
]
# El mismo destino escrito como un único número: lo que se comprueba es lo que el
# resolvedor del sistema entrega al conectar, no el texto de la URL. Si un sistema
# no entiende esa forma, la conexión tampoco llega: en los dos casos no sale nada,
# pero solo donde se entiende (Linux) el motivo puede nombrar la dirección.
DECIMAL = "http://2852039166/v1"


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
    """Sustituye el DNS: los nombres de `nombres` resuelven a lo que dicen, una
    dirección escrita como IP es ella misma y el resto no resuelve."""

    def resolver(host, puerto):
        if host in nombres:
            return nombres[host]
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise socket.gaierror(f"sin resolver: {host}") from None
        return [host]

    monkeypatch.setattr(discovery, "_resolver", resolver)


@pytest.mark.parametrize("url", [*METADATOS, DECIMAL])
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


# --- La clave no viaja sin cifrar a un host que no es de la red propia ---------
#
# Con `http://` la clave va en claro por todo el camino. Hacia esta máquina o
# hacia el LAN (Ollama en otro equipo) es el caso normal y no se toca; hacia un
# host público, el descubrimiento no la envía y las rutas avisan.

PUBLICO = "93.184.216.34"


@contextlib.contextmanager
def _servidor_que_anota(monkeypatch, *, exigir_clave=False):
    """Un servidor local que anota la cabecera Authorization de cada petición.

    Todas las conexiones salientes del proceso se desvían a él, sea cual sea el
    nombre al que se pida: así se prueba el camino completo hacia un «host
    público» sin salir a internet. Rinde las cabeceras recibidas y su puerto.
    """
    recibidas: list[str | None] = []

    class Anota(BaseHTTPRequestHandler):
        def do_GET(self):
            recibidas.append(self.headers.get("Authorization"))
            if exigir_clave and not self.headers.get("Authorization"):
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            cuerpo = json.dumps({"data": [{"id": "m-x"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Anota)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    real = socket.create_connection

    def hacia_el_local(direccion, *args, **kwargs):
        return real(("127.0.0.1", servidor.server_port), *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", hacia_el_local)
    try:
        yield recibidas, servidor.server_port
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434/v1",
        "http://[::1]:11434/v1",
        "http://localhost:11434/v1",
        "http://192.168.1.50:11434/v1",
        "http://10.0.0.5:11434/v1",
        "http://100.64.0.7:11434/v1",
        "https://93.184.216.34/v1",
    ],
)
def test_sin_aviso_en_la_red_propia_ni_con_https(url):
    assert discovery.aviso_clave_en_claro(url, "k") == ""


@pytest.mark.parametrize("url", ["http://93.184.216.34/v1", "http://publico.test/v1"])
def test_aviso_si_la_clave_iria_en_claro_a_un_host_publico(url, monkeypatch):
    _resuelve(monkeypatch, {"publico.test": [PUBLICO]})
    aviso = discovery.aviso_clave_en_claro(url, "k")
    assert "no se envió" in aviso
    assert "http sin cifrar" in aviso
    assert "https" in aviso


def test_sin_clave_que_proteger_no_hay_aviso(monkeypatch):
    _resuelve(monkeypatch, {"publico.test": [PUBLICO]})
    assert discovery.aviso_clave_en_claro("http://publico.test/v1", "") == ""


def test_basta_una_direccion_publica_entre_varias(monkeypatch):
    _resuelve(monkeypatch, {"mixto.test": ["192.168.1.50", PUBLICO]})
    assert discovery.aviso_clave_en_claro("http://mixto.test/v1", "k") != ""


def test_un_nombre_que_no_resuelve_no_avisa_de_nada(monkeypatch):
    _resuelve(monkeypatch, {})
    assert discovery.aviso_clave_en_claro("http://no-resuelve.test/v1", "k") == ""


def test_vivo_envia_la_clave_al_loopback(monkeypatch):
    with _servidor_que_anota(monkeypatch) as (recibidas, puerto):
        ids = discovery.vivo(f"http://127.0.0.1:{puerto}/v1", api_key="k")
    assert ids == ["m-x"]
    assert recibidas == ["Bearer k"]


def test_vivo_no_envia_la_clave_por_http_a_un_host_publico(monkeypatch):
    _resuelve(monkeypatch, {"publico.test": [PUBLICO]})
    with _servidor_que_anota(monkeypatch) as (recibidas, _):
        ids = discovery.vivo("http://publico.test/v1", api_key="secreta")
    assert ids == ["m-x"]
    assert recibidas == [None]


def test_connect_a_un_host_publico_por_http_no_envia_la_clave_y_avisa(
    tmp_path, monkeypatch
):
    cliente = _cliente(tmp_path, monkeypatch)
    _resuelve(monkeypatch, {"publico.test": [PUBLICO]})
    with _servidor_que_anota(monkeypatch) as (recibidas, _):
        respuesta = cliente.post(
            "/api/brains/connect",
            headers=HEADERS,
            json={"name": "x", "base_url": "http://publico.test/v1", "key": "secreta"},
        )
    assert respuesta.status_code == 200
    assert recibidas == [None]
    datos = respuesta.json()
    assert datos["models"] == ["m-x"]
    assert "no se envió" in datos["aviso"]
    assert "http://publico.test/v1" in datos["aviso"]
    assert "secreta" not in respuesta.text


def test_connect_sin_modelos_por_la_clave_retenida_lo_dice_en_el_error(
    tmp_path, monkeypatch
):
    cliente = _cliente(tmp_path, monkeypatch)
    _resuelve(monkeypatch, {"publico.test": [PUBLICO]})
    with _servidor_que_anota(monkeypatch, exigir_clave=True) as (recibidas, _):
        respuesta = cliente.post(
            "/api/brains/connect",
            headers=HEADERS,
            json={"name": "x", "base_url": "http://publico.test/v1", "key": "secreta"},
        )
    assert respuesta.status_code == 400
    assert recibidas == [None]
    assert "sin modelos" in respuesta.json()["detail"]
    assert "http sin cifrar" in respuesta.json()["detail"]
    assert not (tmp_path / "brains.toml").exists()


def test_connect_por_http_al_loopback_envia_la_clave_y_no_avisa(tmp_path, monkeypatch):
    cliente = _cliente(tmp_path, monkeypatch)
    with _servidor_que_anota(monkeypatch) as (recibidas, puerto):
        respuesta = cliente.post(
            "/api/brains/connect",
            headers=HEADERS,
            json={
                "name": "x",
                "base_url": f"http://127.0.0.1:{puerto}/v1",
                "key": "secreta",
            },
        )
    assert respuesta.status_code == 200
    assert recibidas == ["Bearer secreta"]
    assert "aviso" not in respuesta.json()


def test_la_cli_avisa_y_no_envia_la_clave_a_un_host_publico_por_http(
    capsys, tmp_path, monkeypatch
):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    _resuelve(monkeypatch, {"publico.test": [PUBLICO]})
    with _servidor_que_anota(monkeypatch) as (recibidas, _):
        rc = cli.main(
            [
                "brain",
                "connect",
                "x",
                "--base-url",
                "http://publico.test/v1",
                "--kind",
                "local",
                "--key",
                "secreta",
            ]
        )
    salida = capsys.readouterr().out
    assert rc == 0
    assert recibidas == [None]
    assert "aviso: " in salida and "no se envió" in salida
    assert "secreta" not in salida
