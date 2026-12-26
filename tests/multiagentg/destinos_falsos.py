"""Ayudas de los tests de destinos de la sonda: sin salir a la red ni al DNS.

La sonda de cerebros (`mag health`) y el descubrimiento de modelos comparten dos
protecciones (P-055, P-083): no se sale a direcciones de enlace local y la clave no
viaja por http sin cifrar a un host público. Para probarlas sin internet:

- `sin_salida` hace fallar cualquier conexión saliente y anota los intentos: lo que
  no se intenta, no salió;
- `resolver_nombres` sustituye el DNS (la costura `destinos._resolver`);
- `servidor_que_anota` desvía todas las conexiones del proceso a un servidor local
  que anota la cabecera Authorization de cada petición: así se prueba el camino
  completo hacia un «host público» sin tocar internet.
"""

import contextlib
import ipaddress
import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from multiagentg.infrastructure.brain_health import destinos

#: Una dirección pública (global) cualquiera: nunca se conecta a ella de verdad.
PUBLICO = "93.184.216.34"


def sin_salida(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Anota cada intento de abrir un socket y lo hace fallar: nada sale."""
    intentos: list[tuple] = []

    def rechazar(direccion, *args, **kwargs):
        intentos.append(direccion)
        raise OSError("el test no deja salir nada")

    monkeypatch.setattr(socket, "create_connection", rechazar)
    return intentos


def resolver_nombres(
    monkeypatch: pytest.MonkeyPatch, nombres: dict[str, list[str]]
) -> None:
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

    monkeypatch.setattr(destinos, "_resolver", resolver)


#: A name whose answer changes between the lookup of the gate and the lookup of the
#: connection: what each of the two says, in order.
RESPUESTAS_QUE_CAMBIAN = {
    "falla-y-luego-loopback": (None, ["127.0.0.1"]),
    "rebinding-a-loopback": ([PUBLICO], ["127.0.0.1"]),
    "rebinding-a-loopback-ipv6": ([PUBLICO], ["::1"]),
    "rebinding-a-metadatos-por-nat64": ([PUBLICO], ["64:ff9b::a9fe:a9fe"]),
    "una-de-las-dos-es-loopback": ([PUBLICO], [PUBLICO, "127.0.0.1"]),
}


def resolver_por_turnos(
    monkeypatch: pytest.MonkeyPatch, *respuestas: list[str] | None
) -> None:
    """Un DNS que contesta distinto cada vez: cada consulta toma la respuesta
    siguiente, la última para siempre; `None` es una consulta que falla."""
    pendientes = list(respuestas)

    def resolver(host, puerto):
        respuesta = pendientes.pop(0) if len(pendientes) > 1 else pendientes[0]
        if respuesta is None:
            raise socket.gaierror(f"sin resolver: {host}")
        return respuesta

    monkeypatch.setattr(destinos, "_resolver", resolver)


@contextlib.contextmanager
def servidor_que_anota(
    monkeypatch: pytest.MonkeyPatch, *, exigir_clave: bool = False
) -> Iterator[tuple[list[str | None], int]]:
    """Un servidor local que anota la cabecera Authorization de cada petición.

    Todas las conexiones salientes del proceso se desvían a él, sea cual sea el
    nombre al que se pida. Rinde las cabeceras recibidas y su puerto. Con
    `exigir_clave` contesta 401 a quien no la manda.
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
