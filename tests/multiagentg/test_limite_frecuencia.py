"""Límite de frecuencia de las rutas que salen a la red (P-055).

Solo `POST /api/boveda/desbloquear` tenía un freno. `/api/brains/connect` abre
una conexión a la URL que le dan (hasta 10 s cada una) e `/api/investigar` llama
a una API de pago: sin límite, un cliente con el token (la interfaz, un script,
un agente con el `.env` a la vista) las dispara sin freno.
"""

import contextlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.limite_frecuencia import (
    LimiteFrecuencia,
)

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


class Reloj:
    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


def _cliente(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))


# --- La pieza sola ------------------------------------------------------------


def test_pasan_las_primeras_y_la_siguiente_espera_lo_que_falta():
    reloj = Reloj()
    limite = LimiteFrecuencia(maximo=3, ventana_s=60, reloj=reloj)
    assert [limite.reservar() for _ in range(3)] == [0.0, 0.0, 0.0]
    assert limite.reservar() == pytest.approx(60)
    reloj.ahora += 25
    assert limite.reservar() == pytest.approx(35)


def test_la_ventana_se_desliza_y_libera_un_hueco_cada_vez():
    reloj = Reloj()
    limite = LimiteFrecuencia(maximo=2, ventana_s=60, reloj=reloj)
    assert limite.reservar() == 0.0
    reloj.ahora += 30
    assert limite.reservar() == 0.0
    assert limite.reservar() == pytest.approx(30)
    reloj.ahora += 30
    assert limite.reservar() == 0.0
    assert limite.reservar() == pytest.approx(30)


def test_lo_rechazado_no_cuenta_ni_alarga_la_espera():
    reloj = Reloj()
    limite = LimiteFrecuencia(maximo=1, ventana_s=60, reloj=reloj)
    assert limite.reservar() == 0.0
    for _ in range(20):
        assert limite.reservar() == pytest.approx(60)
    reloj.ahora += 60
    assert limite.reservar() == 0.0


def test_un_maximo_que_no_deja_pasar_nada_no_se_acepta():
    with pytest.raises(ValueError):
        LimiteFrecuencia(maximo=0, ventana_s=60)
    with pytest.raises(ValueError):
        LimiteFrecuencia(maximo=1, ventana_s=0)


# --- /api/brains/connect, contra un servidor de verdad ------------------------


@contextlib.contextmanager
def _servidor_de_modelos():
    """Un servidor local que, como Ollama, lista modelos bajo /v1 y cuenta."""
    peticiones: list[str] = []

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self):
            peticiones.append(self.path)
            cuerpo = json.dumps({"data": [{"id": "qwen3:8b"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_port}/v1", peticiones
    finally:
        servidor.shutdown()
        servidor.server_close()


def _conectar(cliente, nombre, base_url, headers=HEADERS):
    return cliente.post(
        "/api/brains/connect",
        headers=headers,
        json={"name": nombre, "base_url": base_url, "kind": "local"},
    )


def test_connect_pasado_el_tope_responde_429_y_no_llama_al_servidor(
    tmp_path, monkeypatch
):
    cliente = _cliente(tmp_path, monkeypatch)
    reloj = Reloj()
    cliente.app.state.limite_connect = LimiteFrecuencia(
        maximo=3, ventana_s=60, reloj=reloj
    )
    with _servidor_de_modelos() as (base, peticiones):
        for i in range(3):
            assert _conectar(cliente, f"uno{i}", base).status_code == 200
        assert len(peticiones) == 3
        bloqueado = _conectar(cliente, "otro", base)
        assert bloqueado.status_code == 429
        assert int(bloqueado.headers["retry-after"]) == 60
        assert "reintenta en 60 s" in bloqueado.json()["detail"]
        assert len(peticiones) == 3
        reloj.ahora += 61
        assert _conectar(cliente, "otro", base).status_code == 200
        assert len(peticiones) == 4


def test_connect_sin_bearer_es_401_y_no_gasta_el_cupo(tmp_path, monkeypatch):
    cliente = _cliente(tmp_path, monkeypatch)
    cliente.app.state.limite_connect = LimiteFrecuencia(
        maximo=2, ventana_s=60, reloj=Reloj()
    )
    with _servidor_de_modelos() as (base, peticiones):
        for _ in range(5):
            sin_token = _conectar(cliente, "x", base, headers={"host": "127.0.0.1"})
            assert sin_token.status_code == 401
        assert _conectar(cliente, "uno", base).status_code == 200
        assert _conectar(cliente, "dos", base).status_code == 200
        assert _conectar(cliente, "tres", base).status_code == 429
        assert len(peticiones) == 2


def test_connect_trae_un_tope_razonable_de_serie(tmp_path, monkeypatch):
    """Sin inyectar nada: 10 por minuto, el que lleva una app recién creada."""
    cliente = _cliente(tmp_path, monkeypatch)
    with _servidor_de_modelos() as (base, peticiones):
        estados = [_conectar(cliente, f"p{i}", base).status_code for i in range(12)]
    assert estados[:10] == [200] * 10
    assert estados[10:] == [429, 429]
    assert len(peticiones) == 10


# --- /api/investigar ----------------------------------------------------------


class _Respuesta:
    def read(self):
        return json.dumps(
            {"results": [{"title": "t", "url": "https://x.example", "content": "r"}]}
        ).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def investigaciones(monkeypatch):
    """Corta la red en `urlopen` (no hay servidor local de una API https de pago):
    la lista recoge lo que saldría hacia ella, una consulta por llamada."""
    llamadas: list[str] = []

    def urlopen_falso(pedido, *args, **kwargs):
        llamadas.append(json.loads(pedido.data)["query"])
        return _Respuesta()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen_falso)
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    return llamadas


def _investigar(cliente, consulta="algo", headers=HEADERS):
    return cliente.post("/api/investigar", headers=headers, json={"consulta": consulta})


def test_investigar_pasado_el_tope_responde_429_y_no_sale_a_la_red(
    tmp_path, monkeypatch, investigaciones
):
    cliente = _cliente(tmp_path, monkeypatch)
    reloj = Reloj()
    cliente.app.state.limite_investigar = LimiteFrecuencia(
        maximo=2, ventana_s=60, reloj=reloj
    )
    assert _investigar(cliente, "a").status_code == 200
    assert _investigar(cliente, "b").status_code == 200
    bloqueado = _investigar(cliente, "c")
    assert bloqueado.status_code == 429
    assert int(bloqueado.headers["retry-after"]) == 60
    assert investigaciones == ["a", "b"]
    reloj.ahora += 61
    assert _investigar(cliente, "c").status_code == 200
    assert investigaciones == ["a", "b", "c"]


def test_investigar_sin_bearer_es_401_y_no_gasta_el_cupo(
    tmp_path, monkeypatch, investigaciones
):
    cliente = _cliente(tmp_path, monkeypatch)
    cliente.app.state.limite_investigar = LimiteFrecuencia(
        maximo=1, ventana_s=60, reloj=Reloj()
    )
    for _ in range(5):
        assert _investigar(cliente, headers={"host": "127.0.0.1"}).status_code == 401
    assert _investigar(cliente, "a").status_code == 200
    assert _investigar(cliente, "b").status_code == 429
    assert investigaciones == ["a"]


def test_investigar_con_una_consulta_vacia_es_400_y_no_gasta_el_cupo(
    tmp_path, monkeypatch, investigaciones
):
    cliente = _cliente(tmp_path, monkeypatch)
    cliente.app.state.limite_investigar = LimiteFrecuencia(
        maximo=1, ventana_s=60, reloj=Reloj()
    )
    assert _investigar(cliente, "   ").status_code == 400
    assert _investigar(cliente, "a").status_code == 200
    assert investigaciones == ["a"]


def test_investigar_trae_un_tope_razonable_de_serie(
    tmp_path, monkeypatch, investigaciones
):
    cliente = _cliente(tmp_path, monkeypatch)
    estados = [_investigar(cliente, f"q{i}").status_code for i in range(12)]
    assert estados[:10] == [200] * 10
    assert estados[10:] == [429, 429]
    assert len(investigaciones) == 10


def test_cada_app_tiene_sus_propios_limites(tmp_path, monkeypatch, investigaciones):
    primera = _cliente(tmp_path, monkeypatch)
    segunda = _cliente(tmp_path, monkeypatch)
    for i in range(10):
        assert _investigar(primera, f"q{i}").status_code == 200
    assert _investigar(primera, "q").status_code == 429
    assert _investigar(segunda, "q").status_code == 200
