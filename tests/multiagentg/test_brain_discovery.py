"""Descubrimiento: catálogo LiteLLM + /v1/models vivo + fusión."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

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


# Los límites de la petición (esquemas, redirecciones, tope de bytes, plazo
# total) los prueban, contra `vivo` y contra la sonda de `mag health` a la vez,
# los tests de `test_modelos_en_vivo.py` (P-071).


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
