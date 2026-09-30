"""Descubrimiento: catálogo LiteLLM + /v1/models vivo + fusión."""

import contextlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

import pytest

from multiagentg.infrastructure.brain_discovery import discovery


def test_catalogo_conoce_openai():
    ids = discovery.catalogo("openai")
    assert "gpt-4o" in ids or "gpt-4" in ids


def test_catalogo_proveedor_raro_no_revienta():
    assert discovery.catalogo("proveedor-que-no-existe-xyz") == []


class _Modelos(BaseHTTPRequestHandler):
    def do_GET(self):
        cuerpo = json.dumps({"data": [{"id": "m-x"}, {"id": "m-y"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, format, *args):
        pass


def test_vivo_lista_modelos_del_servidor():
    servidor = HTTPServer(("127.0.0.1", 0), _Modelos)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        ids = discovery.vivo(f"http://127.0.0.1:{servidor.server_port}/v1", api_key="k")
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert ids == ["m-x", "m-y"]


def test_vivo_caido_devuelve_vacio():
    assert discovery.vivo("http://127.0.0.1:1/v1", api_key="k") == []


@contextlib.contextmanager
def _servir(manejador):
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), manejador)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield servidor
    finally:
        servidor.shutdown()
        servidor.server_close()


def _json_ok(manejador, datos):
    cuerpo = json.dumps(datos).encode()
    manejador.send_response(200)
    manejador.send_header("Content-Type", "application/json")
    manejador.send_header("Content-Length", str(len(cuerpo)))
    manejador.end_headers()
    manejador.wfile.write(cuerpo)


def test_vivo_solo_habla_http_y_https(tmp_path):
    """file:// leería un fichero local como si fuera la lista de modelos."""
    (tmp_path / "models").write_text(
        json.dumps({"data": [{"id": "fichero-local"}]}), encoding="utf-8"
    )
    assert discovery.vivo(tmp_path.as_uri()) == []
    assert discovery.vivo("ftp://127.0.0.1:1/v1") == []
    assert discovery.vivo("127.0.0.1:1/v1") == []


def test_vivo_no_sigue_redirecciones_a_otro_host():
    """Ni el destino recibe la petición ni, menos, la clave (SSRF)."""
    llegadas: list[str | None] = []

    class Destino(BaseHTTPRequestHandler):
        def do_GET(self):
            llegadas.append(self.headers.get("Authorization"))
            _json_ok(self, {"data": [{"id": "interno"}]})

        def log_message(self, format, *args):
            pass

    with _servir(Destino) as destino:

        class Origen(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header(
                    "Location", f"http://127.0.0.1:{destino.server_port}/v1/models"
                )
                self.end_headers()

            def log_message(self, format, *args):
                pass

        with _servir(Origen) as origen:
            ids = discovery.vivo(
                f"http://127.0.0.1:{origen.server_port}/v1", api_key="secreta"
            )
    assert ids == []
    assert llegadas == []


def test_vivo_no_sigue_redirecciones_ni_en_el_mismo_host():
    llegadas: list[tuple[str, str | None]] = []

    class Servidor(BaseHTTPRequestHandler):
        def do_GET(self):
            llegadas.append((self.path, self.headers.get("Authorization")))
            if self.path == "/v1/models":
                self.send_response(301)
                self.send_header("Location", "/v1/otro")
                self.end_headers()
                return
            _json_ok(self, {"data": [{"id": "m-redirigido"}]})

        def log_message(self, format, *args):
            pass

    with _servir(Servidor) as servidor:
        ids = discovery.vivo(
            f"http://127.0.0.1:{servidor.server_port}/v1", api_key="secreta"
        )
    assert ids == []
    assert [ruta for ruta, _ in llegadas] == ["/v1/models"]


def test_vivo_limita_el_tamano_de_la_respuesta(monkeypatch):
    class Grande(BaseHTTPRequestHandler):
        def do_GET(self):
            _json_ok(self, {"data": [{"id": f"m-{n:05d}"} for n in range(2000)]})

        def log_message(self, format, *args):
            pass

    monkeypatch.setattr(discovery, "MAX_BYTES_RESPUESTA", 2048)
    with _servir(Grande) as servidor:
        assert discovery.vivo(f"http://127.0.0.1:{servidor.server_port}/v1") == []
    monkeypatch.setattr(discovery, "MAX_BYTES_RESPUESTA", 1_000_000)
    with _servir(Grande) as servidor:
        assert (
            len(discovery.vivo(f"http://127.0.0.1:{servidor.server_port}/v1")) == 2000
        )


def test_vivo_corta_a_un_servidor_que_gotea():
    """Un byte cada 0,3 s no dispara el timeout de cada lectura: hace falta un
    plazo total."""
    parar = threading.Event()

    class Gotea(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            try:
                self.wfile.write(b'{"data": [')
                self.wfile.flush()
                # Acaba solo a los 8 s: el test no se cuelga aunque falle.
                for _ in range(26):
                    if parar.wait(0.3):
                        return
                    self.wfile.write(b" ")
                    self.wfile.flush()
                self.wfile.write(b"]}")
            except OSError:
                return

        def log_message(self, format, *args):
            pass

    with _servir(Gotea) as servidor:
        inicio = time.monotonic()
        try:
            ids = discovery.vivo(
                f"http://127.0.0.1:{servidor.server_port}/v1", timeout_seg=1
            )
            espera = time.monotonic() - inicio
        finally:
            parar.set()
    assert ids == []
    assert espera < 4


@pytest.mark.parametrize(
    ("proveedor", "entrada", "esperada"),
    [
        ("ollama", "http://127.0.0.1:11434", "http://127.0.0.1:11434/v1"),
        ("ollama", "http://127.0.0.1:11434/", "http://127.0.0.1:11434/v1"),
        ("ollama", "http://127.0.0.1:11434/v1", "http://127.0.0.1:11434/v1"),
        ("ollama", "http://127.0.0.1:11434/v1/", "http://127.0.0.1:11434/v1"),
        ("ollama", "https://proxy.example/ollama", "https://proxy.example/ollama/v1"),
        ("ollama", "", ""),
        ("nvidia", "http://127.0.0.1:1234", "http://127.0.0.1:1234"),
        ("openai", "https://api.example/v1/", "https://api.example/v1/"),
    ],
)
def test_normalizar_base_url_solo_toca_ollama(proveedor, entrada, esperada):
    assert discovery.normalizar_base_url(proveedor, entrada) == esperada


def test_aviso_sin_vivos_dice_donde_se_busco():
    aviso = discovery.aviso_sin_vivos("http://127.0.0.1:11434/v1/")
    assert "0 modelos en vivo" in aviso
    assert "http://127.0.0.1:11434/v1/models" in aviso
    assert "catálogo" in aviso


def test_fusionar_prefiere_vivo_y_marca_origen():
    modelos = discovery.fusionar(["a", "b"], ["b", "c"])
    por_id = {m.id: m for m in modelos}
    assert sorted(por_id) == ["b", "c"]
    assert por_id["b"].origen == "vivo"
    assert por_id["c"].origen == "vivo"
    assert all(m.enabled for m in modelos)


def test_fusionar_sin_vivo_usa_catalogo():
    modelos = discovery.fusionar(["a"], [])
    assert [m.id for m in modelos] == ["a"]
    assert modelos[0].origen == "catalogo"
