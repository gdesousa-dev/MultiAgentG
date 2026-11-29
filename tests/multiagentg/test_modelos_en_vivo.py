"""Un solo camino para pedirle a un cerebro su lista de modelos (P-071).

`brain_discovery.vivo` (lista los ids para la interfaz) y `brain_health.SondaHttp`
(`mag health`) hacen el mismo `GET {base_url}/models`. Antes eran dos
implementaciones con límites distintos: `vivo` cortaba al servidor que gotea pero
`SondaHttp` no, y una URL mal formada tumbaba la sonda pero no `vivo`. Ahora
`vivo` llama a la sonda, y este conjunto de tests comprueba los límites de la
petición (esquemas, redirecciones, tope de bytes, plazo total) contra LAS DOS
puertas de entrada con los mismos casos.
"""

import contextlib
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from multiagentg.application.brain_routing.sonda import ResultadoSonda
from multiagentg.infrastructure.brain_discovery import discovery
from multiagentg.infrastructure.brain_health import SondaHttp, sonda
from tests.multiagentg.plazos import MARGEN_S, RETENCION_S
from tests.multiagentg.servidor_falso import ServidorFalso, puerto_libre

VIAS = ["vivo", "sonda"]


def _listar(via: str, url: str, clave: str | None = None, plazo: float = MARGEN_S):
    """Los ids que ve cada puerta de entrada, como lista.

    El plazo por defecto es el margen que la repo da a lo medido con el
    equipo cargado: cinco segundos a mano hacían que la sonda, en la misma
    corrida, devolviera [] mientras la otra puerta de entrada —el mismo
    camino— contestaba.
    """
    if via == "vivo":
        return discovery.vivo(url, clave or "", int(plazo))
    return list(SondaHttp().probar(url, clave, plazo).modelos)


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


@pytest.mark.parametrize("via", VIAS)
def test_lista_los_ids_ordenados_y_manda_la_clave_como_bearer(via) -> None:
    with ServidorFalso(clave="k-1", modelos=("b", "a", "b")) as srv:
        assert _listar(via, srv.url, "k-1") == ["a", "b"]
        assert [p.autorizacion for p in srv.peticiones] == ["Bearer k-1"]
        assert [p.ruta for p in srv.peticiones] == ["/v1/models"]


@pytest.mark.parametrize("via", VIAS)
def test_solo_habla_http_y_https(via, tmp_path) -> None:
    """file:// leería un fichero local como si fuera la lista de modelos."""
    (tmp_path / "models").write_text(
        json.dumps({"data": [{"id": "fichero-local"}]}), encoding="utf-8"
    )
    assert _listar(via, tmp_path.as_uri()) == []
    assert _listar(via, "ftp://127.0.0.1:1/v1") == []
    assert _listar(via, "127.0.0.1:1/v1") == []


@pytest.mark.parametrize("via", VIAS)
def test_una_url_malformada_no_revienta(via) -> None:
    """Es lo que escribe el usuario: la respuesta es «nada», no una traza."""
    assert _listar(via, "http://[::1") == []
    assert _listar(via, "http://127.0.0.1:99999/v1") == []


@pytest.mark.parametrize("via", VIAS)
def test_servidor_caido_o_con_error_http_da_lista_vacia(via) -> None:
    assert _listar(via, f"http://127.0.0.1:{puerto_libre()}/v1", "k") == []
    for estado in (401, 404, 500):
        with ServidorFalso(estado_modelos=estado) as srv:
            assert _listar(via, srv.url) == []


@pytest.mark.parametrize("via", VIAS)
def test_una_respuesta_que_no_es_una_lista_de_modelos_da_lista_vacia(via) -> None:
    for cuerpo in (b"no es json", b'["a"]', b'{"data": "x"}', b'{"data": [1, {}]}'):
        with ServidorFalso(cuerpo_modelos=cuerpo) as srv:
            assert _listar(via, srv.url) == []


@pytest.mark.parametrize("via", VIAS)
def test_no_sigue_redirecciones_a_otro_host(via) -> None:
    """Ni el destino recibe la petición ni, menos, la clave (SSRF)."""
    with ServidorFalso(modelos=("interno",)) as destino:
        with ServidorFalso(redireccion_modelos=destino.url + "/models") as origen:
            assert _listar(via, origen.url, "secreta") == []
            assert len(origen.peticiones) == 1
        assert destino.peticiones == []


@pytest.mark.parametrize("via", VIAS)
def test_no_sigue_redirecciones_ni_en_el_mismo_host(via) -> None:
    with ServidorFalso(redireccion_modelos="/v1/otro") as srv:
        assert _listar(via, srv.url, "secreta") == []
        assert [p.ruta for p in srv.peticiones] == ["/v1/models"]


@pytest.mark.parametrize("via", VIAS)
def test_limita_el_tamano_de_la_respuesta(via, monkeypatch) -> None:
    modelos = tuple(f"m-{n:05d}" for n in range(2000))
    with ServidorFalso(modelos=modelos) as srv:
        monkeypatch.setattr(sonda, "MAX_BYTES", 2048)
        assert _listar(via, srv.url) == []
        monkeypatch.setattr(sonda, "MAX_BYTES", 1_000_000)
        assert len(_listar(via, srv.url)) == 2000


def test_el_tope_por_defecto_admite_una_lista_real_grande() -> None:
    """Las listas de los agregadores pasan de 1 MiB: el tope no puede ser menor
    que el que ya usaba `vivo` (4 MiB) o `mag health` las daría por inválidas."""
    assert sonda.MAX_BYTES >= 4 * 1024 * 1024


@pytest.mark.parametrize("via", VIAS)
def test_corta_a_un_servidor_que_gotea(via) -> None:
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
                # Acaba solo tras RETENCION_S: el test no se cuelga aunque falle.
                for _ in range(int(RETENCION_S / 0.3)):
                    if parar.wait(0.3):
                        return
                    self.wfile.write(b" ")
                    self.wfile.flush()
                self.wfile.write(b'{"id": "tarde"}]}')
            except OSError:
                return

        def log_message(self, format, *args):
            pass

    with _servir(Gotea) as servidor:
        inicio = time.monotonic()
        try:
            ids = _listar(via, f"http://127.0.0.1:{servidor.server_port}/v1", None, 1)
            espera = time.monotonic() - inicio
        finally:
            parar.set()
    assert ids == []
    assert espera < RETENCION_S


@contextlib.contextmanager
def _servidor_que_gotea_las_cabeceras():
    """Un servidor que escribe las cabeceras de la respuesta de byte en byte.

    Rinde la URL y un evento que se activa cuando el servidor deja de escribir:
    o porque el cliente cortó el socket (la escritura falla) o, como tope para que
    un fallo no cuelgue el test, tras RETENCION_S.
    """
    parar = threading.Event()
    terminado = threading.Event()

    class GoteaCabeceras(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Lento: ")
                self.wfile.flush()
                for _ in range(int(RETENCION_S / 0.3)):
                    if parar.wait(0.3):
                        return
                    self.wfile.write(b"x")
                    self.wfile.flush()
            except OSError:
                return
            finally:
                terminado.set()

        def log_message(self, format, *args):
            pass

    with _servir(GoteaCabeceras) as servidor:
        try:
            yield f"http://127.0.0.1:{servidor.server_port}/v1", terminado
        finally:
            parar.set()


@pytest.mark.parametrize("via", VIAS)
def test_corta_a_un_servidor_que_gotea_las_cabeceras(via) -> None:
    """P-081: el plazo total cubre también las cabeceras, no solo el cuerpo.

    Con un byte cada 0,3 s el timeout de cada lectura no salta nunca: la sonda
    tardaba lo que quisiera el servidor (12 s medidos con un plazo de 1) y daba
    el servidor por alcanzable.
    """
    with _servidor_que_gotea_las_cabeceras() as (url, terminado):
        inicio = time.monotonic()
        ids = _listar(via, url, None, 1)
        espera = time.monotonic() - inicio
        assert terminado.wait(MARGEN_S), (
            "la sonda dejó el socket abierto, leyendo al servidor"
        )
    assert ids == []
    assert espera < RETENCION_S


def test_la_sonda_dice_tiempo_agotado_con_un_servidor_que_gotea_las_cabeceras() -> None:
    with _servidor_que_gotea_las_cabeceras() as (url, _terminado):
        resultado = SondaHttp().probar(url, None, 1)
    assert not resultado.alcanzable
    assert resultado.error == "tiempo agotado"
    assert resultado.http_status is None


@pytest.mark.parametrize("via", VIAS)
def test_el_plazo_cubre_tambien_la_conexion(via, monkeypatch) -> None:
    """Una conexión (o una resolución de nombre) que no acaba no alarga la sonda."""
    liberar = threading.Event()

    def conexion_que_no_acaba(direccion, *args, **kwargs):
        liberar.wait(RETENCION_S)
        raise OSError("liberada por el test")

    monkeypatch.setattr(socket, "create_connection", conexion_que_no_acaba)
    try:
        inicio = time.monotonic()
        assert _listar(via, "http://127.0.0.1:1/v1", None, 1) == []
        assert time.monotonic() - inicio < RETENCION_S
    finally:
        liberar.set()


@pytest.mark.parametrize("via", VIAS)
def test_un_servidor_que_no_contesta_agota_el_plazo(via) -> None:
    with ServidorFalso(retraso_modelos_s=RETENCION_S) as srv:
        inicio = time.monotonic()
        assert _listar(via, srv.url, None, 1) == []
        assert time.monotonic() - inicio < RETENCION_S


def test_vivo_no_tiene_camino_propio(monkeypatch) -> None:
    """`vivo` es la sonda con la salida reducida a la lista: lo que la sonda
    contesta es, sin más, lo que `vivo` devuelve."""
    vistas = []

    def falsa(self, base_url, api_key, timeout_s):
        vistas.append((base_url, api_key, timeout_s))
        return ResultadoSonda(
            alcanzable=True, http_status=200, modelos=("x", "y"), lista_valida=True
        )

    monkeypatch.setattr(SondaHttp, "probar", falsa)
    assert discovery.vivo("http://a.example/v1", "k", 7) == ["x", "y"]
    assert discovery.vivo("http://a.example/v1") == ["x", "y"]
    assert vistas == [
        ("http://a.example/v1", "k", 7),
        ("http://a.example/v1", None, 10),
    ]
