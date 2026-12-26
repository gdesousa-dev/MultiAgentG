"""Adaptador HTTP del puerto SondaCerebro (infrastructure).

Pide `GET {base_url}/models` y mide lo que tarda. Es el ÚNICO camino que hay para
preguntarle a un cerebro qué modelos sirve: `mag health` usa el resultado entero
y `brain_discovery.vivo` lo reduce a la lista de ids (P-071). Distingue un
servidor caído de uno que responde sin modelos y conserva el código HTTP.

La URL la escribe el usuario (o la interfaz), así que la petición se acota:

- solo http y https (con file:// se leería un fichero local como lista);
- no sigue redirecciones: urllib reenviaría la cabecera Authorization al
  destino, sea de quien sea, y quien redirige da una URL mal escrita, no un
  destino nuevo;
- no sale a direcciones de enlace local (los metadatos de la nube) y no manda la
  clave por http sin cifrar a un host que no es de la red propia: lo dice el
  resultado (`destino_bloqueado`, `clave_retenida`). Son las dos protecciones de
  P-055 y viven en `destinos`: valen para `mag health` igual que para el
  descubrimiento (P-083);
- lee como mucho `MAX_BYTES` y tarda como mucho `timeout_s` segundos EN TOTAL,
  contando la resolución del nombre, la conexión, las cabeceras y el cuerpo
  (P-081): el timeout del socket es por lectura y un servidor que gotea un byte
  cada pocos segundos nunca lo dispara.

El loopback y la red local siguen permitidos: Ollama en la misma máquina es el
caso normal. El loopback, además, queda fuera del proxy del entorno (B-14): a
esta máquina se sale directo, un proxy corporativo de por medio no ve la
petición ni la clave.
"""

import contextlib
import http.client
import json
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace

from multiagentg.application.brain_routing.sonda import ResultadoSonda
from multiagentg.infrastructure.brain_health import destinos

ESQUEMAS_PERMITIDOS = ("http", "https")
# Una lista de modelos real pesa de decenas a cientos de KB y la de un agregador
# puede pasar de 1 MiB: 4 MiB de margen sin dejar que un servidor llene la memoria.
MAX_BYTES = 4 * 1024 * 1024
# Lo mínimo que se le da al timeout de un socket: con 0 o menos, Python lo toma por
# «sin timeout» o lo rechaza.
_TIMEOUT_MINIMO_S = 0.001


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Plazo:
    """El plazo de pared de una sonda: lo que lo pasa se corta, no se espera.

    `SondaHttp.probar` corre la petición en un hilo aparte y espera como mucho
    `segundos`. Al vencer, `cortar` corta los sockets que el hilo tenga abiertos
    para que no siga leyendo a un servidor que gotea: sin eso el hilo abandonado
    seguiría colgado de él. El socket se anota en cuanto conecta, y el de TLS
    antes de su apretón, porque se queda con el descriptor del primero. Cada
    dirección del nombre se intenta con el tiempo que QUEDA y no con el plazo
    entero (P-088): con N direcciones mudas, el hilo acababa N plazos después.
    """

    def __init__(self, segundos: float) -> None:
        self._limite = time.monotonic() + segundos
        self._cerrojo = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._vencido = False

    def restante(self) -> float:
        return self._limite - time.monotonic()

    def comprobar(self) -> None:
        """TimeoutError si ya venció: para no seguir con lo que nadie va a leer."""
        if self._vencido or self.restante() <= 0:
            raise TimeoutError("tiempo agotado")

    def registrar(self, sock: socket.socket | None) -> None:
        """Anota un socket abierto para poder cortarlo si se vence el plazo."""
        if sock is None:
            return
        with self._cerrojo:
            if not self._vencido:
                self._sockets.append(sock)
                return
        _apagar(sock)
        raise TimeoutError("tiempo agotado")

    def cortar(self) -> None:
        with self._cerrojo:
            self._vencido = True
            sockets = list(self._sockets)
        for sock in sockets:
            _apagar(sock)


def _apagar(sock: socket.socket) -> None:
    """Cut the socket so that a read blocked on it in another thread ends.

    The shutdown does it on Linux. Windows also needs the handle closed, and
    `close` is not enough: while a `makefile` is open (urllib holds one from the
    headers on) it only marks the socket, so the handle is detached and closed.
    Not on Linux, where the close wakes nothing and the number would be free for
    another socket while the reader may still use it.

    Both calls are the base class's: on a TLS socket its own `shutdown` and
    `detach` drop the TLS object under the thread that is reading it.
    """
    with contextlib.suppress(OSError):
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    if sys.platform == "win32":
        # -1 once closed or handed over to TLS: there is nothing left to close.
        handle = socket.socket.detach(sock)
        if handle != -1:
            with contextlib.suppress(OSError):
                socket.close(handle)


def _conectar(
    plazo: _Plazo, direccion: tuple[str, int], juzgadas: list[str] | None = None
) -> socket.socket:
    """La conexión TCP, dirección a dirección, con el tiempo que queda en cada una.

    `socket.create_connection` con el nombre daría a cada dirección el timeout
    entero: con N direcciones mudas, N plazos. Cada intento recibe solo lo que
    queda. El socket se anota en cuanto conecta, antes del apretón TLS, para que
    `cortar` también lo corte ahí.

    `juzgadas` are the answers the destination was judged by: the connection goes
    to one of them and the name is not looked up again, so a DNS that changes its
    answer (rebinding) reaches nothing. With None nothing was judged (the proxy's
    own host, or a fixed destination) and the name is resolved here.
    """
    host, puerto = direccion
    ultimo: OSError = socket.gaierror(socket.EAI_NONAME, "el nombre no resuelve")
    for ip in destinos._resolver(host, puerto) if juzgadas is None else juzgadas:
        plazo.comprobar()
        try:
            sock = socket.create_connection(
                (ip, puerto), timeout=max(plazo.restante(), _TIMEOUT_MINIMO_S)
            )
        except OSError as exc:
            ultimo = exc
            continue
        plazo.registrar(sock)
        return sock
    raise ultimo


def _abridor(
    plazo: _Plazo, *, sin_proxy: bool = False, juzgadas: list[str] | None = None
) -> urllib.request.OpenerDirector:
    """Un abridor de urllib cuyas conexiones anotan su socket en el plazo.

    Es el de siempre (proxies del entorno, errores HTTP como excepciones) más dos
    cosas: no sigue redirecciones y cada conexión registra su socket al
    establecerse. urllib suelta la referencia a él al recibir las cabeceras, y por
    eso el registro no puede ser la conexión sino el socket mismo.

    `sin_proxy` is the loopback exclusion (B-14): when the destination is this
    machine the request is never handed to a proxy from the environment. An
    Ollama on 127.0.0.1 is the product's normal case, and a proxy in between
    would both fail to reach it and see the profile's key. Measured before this
    exclusion existed: with `HTTP_PROXY` set and `NO_PROXY` silent, the probe to
    a loopback server failed with "conexion rechazada" and the server never saw
    the request, because urllib sent it to the proxy. An empty `ProxyHandler`
    removes the environment's handler, which `build_opener` installs by default.

    `juzgadas` (see `_conectar`) applies to a direct connection: through a proxy
    the connection is the proxy's, and the proxy resolves the name.
    """

    class Http(http.client.HTTPConnection):
        juzgadas: list[str] | None = None

        def connect(self) -> None:
            self._create_connection = self._crear
            super().connect()

        def _crear(self, direccion, timeout=None, source_address=None):
            return _conectar(plazo, direccion, self.juzgadas)

    class Https(Http, http.client.HTTPSConnection):
        pass

    def conexion_de(clase: type[Http], pedido: urllib.request.Request):
        # A proxy handler has already replaced the host of a proxied request.
        directa = pedido.host == urllib.request.Request(pedido.full_url).host

        def construir(host: str, **opciones) -> Http:
            conexion = clase(host, **opciones)
            conexion.juzgadas = juzgadas if directa else None
            return conexion

        return construir

    class Tls(ssl.SSLSocket):
        # `wrap_socket` moves the handle out of the socket `_conectar` registered:
        # without this one the cut would reach nothing over https.
        def do_handshake(self, block: bool = False) -> None:
            plazo.registrar(self)
            super().do_handshake(block)

    contexto = ssl.create_default_context()
    contexto.sslsocket_class = Tls

    class ManejadorHttp(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(conexion_de(Http, req), req)

    class ManejadorHttps(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(conexion_de(Https, req), req, context=contexto)

    proxy = (
        urllib.request.ProxyHandler({}) if sin_proxy else urllib.request.ProxyHandler()
    )
    return urllib.request.build_opener(
        _SinRedirecciones, ManejadorHttp, ManejadorHttps(context=contexto), proxy
    )


def _describir(exc: BaseException) -> str:
    """Una frase sobre qué falló, sin la URL ni nada que lleve la clave."""
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, BaseException):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return "tiempo agotado"
    if isinstance(exc, ConnectionRefusedError):
        return "conexión rechazada"
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    return type(exc).__name__


def _modelos_de(cuerpo: bytes) -> tuple[str, ...] | None:
    """Los ids de una lista de modelos OpenAI; None si no tiene esa forma."""
    try:
        datos = json.loads(cuerpo.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(datos, dict) or not isinstance(datos.get("data"), list):
        return None
    return tuple(
        sorted(
            {
                item["id"]
                for item in datos["data"]
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
        )
    )


def _leer_acotado(respuesta, maximo: int, plazo: _Plazo) -> bytes:
    """Lee hasta `maximo` + 1 bytes (uno de más delata que se pasó) y hasta el plazo.

    Lanza TimeoutError si el cuerpo no termina a tiempo.
    """
    partes: list[bytes] = []
    total = 0
    while total <= maximo:
        trozo = respuesta.read1(min(65536, maximo + 1 - total))
        if not trozo:
            break
        total += len(trozo)
        partes.append(trozo)
        plazo.comprobar()
    return b"".join(partes)


def _tope_legible(maximo: int) -> str:
    mib = 1024 * 1024
    return (
        f"{maximo // mib} MiB"
        if maximo >= mib and maximo % mib == 0
        else (f"{maximo} bytes")
    )


def _pedir(
    base_url: str,
    api_key: str | None,
    plazo: _Plazo,
    inicio: float,
    *,
    sin_proxy: bool,
    juzgadas: list[str],
) -> ResultadoSonda:
    """El `GET {base_url}/models` y lo que contestó, dentro del plazo."""
    try:
        pedido = urllib.request.Request(
            base_url.rstrip("/") + "/models",
            headers={"Accept": "application/json"},
        )
        if api_key:
            pedido.add_header("Authorization", "Bearer " + api_key)
        plazo.comprobar()
        abrir = _abridor(plazo, sin_proxy=sin_proxy, juzgadas=juzgadas).open
        with abrir(pedido, timeout=max(plazo.restante(), _TIMEOUT_MINIMO_S)) as resp:
            estado = resp.status
            cuerpo = _leer_acotado(resp, MAX_BYTES, plazo)
    except urllib.error.HTTPError as exc:
        exc.close()
        return ResultadoSonda(
            alcanzable=True,
            latencia_ms=_ms(inicio),
            http_status=exc.code,
        )
    except (OSError, http.client.HTTPException, ValueError) as exc:
        return ResultadoSonda(alcanzable=False, error=_describir(exc))
    latencia = _ms(inicio)
    if len(cuerpo) > MAX_BYTES:
        return ResultadoSonda(
            alcanzable=True,
            latencia_ms=latencia,
            http_status=estado,
            error=f"la respuesta pasa de {_tope_legible(MAX_BYTES)}",
        )
    modelos = _modelos_de(cuerpo)
    return ResultadoSonda(
        alcanzable=True,
        latencia_ms=latencia,
        http_status=estado,
        modelos=modelos or (),
        lista_valida=modelos is not None,
    )


def _sondear(base_url: str, api_key: str | None, plazo: _Plazo) -> ResultadoSonda:
    """Comprueba el destino y pide la lista; corre en el hilo de `probar`.

    Las dos protecciones de destino (`destinos`) van antes de abrir nada: a una
    dirección de enlace local no se sale, y a un host público por http se pregunta
    SIN la clave y el resultado lo dice (`clave_retenida`).

    La exclusión de loopback (B-14) sale de la misma resolución: si todo a lo
    que apunta el host es esta máquina, la petición se manda SIN proxy
    (`sin_proxy`), porque un proxy del entorno no debe ver ni una petición a
    Ollama en 127.0.0.1 ni la clave que lleva. Lo decide `destinos`, por lo que
    el host resuelve, no por cómo está escrita la URL.
    """
    inicio = time.perf_counter()
    respuestas = destinos.respuestas(base_url)
    destinatarios = destinos.direcciones_de(respuestas)
    motivo = destinos.bloqueo_de(destinatarios)
    if motivo:
        return ResultadoSonda(alcanzable=False, error=motivo, destino_bloqueado=True)
    retenida = bool(api_key) and destinos.clave_iria_en_claro(base_url, destinatarios)
    loopback = destinos.es_loopback(destinatarios)
    resultado = _pedir(
        base_url,
        None if retenida else api_key,
        plazo,
        inicio,
        sin_proxy=loopback,
        juzgadas=respuestas,
    )
    return replace(resultado, clave_retenida=retenida and resultado.alcanzable)


class SondaHttp:
    def probar(
        self, base_url: str, api_key: str | None, timeout_s: float
    ) -> ResultadoSonda:
        try:
            esquema = urllib.parse.urlsplit(base_url).scheme
        except ValueError:
            esquema = ""
        if esquema not in ESQUEMAS_PERMITIDOS:
            return ResultadoSonda(
                alcanzable=False, error="esquema no soportado (solo http o https)"
            )
        plazo = _Plazo(timeout_s)
        salida: list[ResultadoSonda | Exception] = []

        def trabajar() -> None:
            try:
                salida.append(_sondear(base_url, api_key, plazo))
            except Exception as exc:
                salida.append(exc)

        hilo = threading.Thread(target=trabajar, name="sonda-cerebro", daemon=True)
        hilo.start()
        hilo.join(timeout_s)
        if hilo.is_alive():
            plazo.cortar()
            return ResultadoSonda(alcanzable=False, error="tiempo agotado")
        if not salida:
            return ResultadoSonda(
                alcanzable=False, error="la sonda terminó sin dar nada"
            )
        resultado = salida[0]
        if isinstance(resultado, Exception):
            raise resultado
        return resultado


def _ms(inicio: float) -> int:
    return int((time.perf_counter() - inicio) * 1000)
