"""Tope del cuerpo de las peticiones HTTP (middleware ASGI puro).

Ni uvicorn ni starlette acotan el cuerpo: un `body: dict` se lee entero en
memoria, y FastAPI lo lee antes de que el handler mire el Bearer. Aquí se
rechaza con 413 lo que pase de `maximo` bytes, tanto si la petición declara su
Content-Length (se corta sin leer nada) como si lo va soltando a trozos (se
cuenta al vuelo).

Quedan fuera las subidas de ficheros y los cuerpos binarios (`multipart/*` y
`application/octet-stream`): su tamaño lo decide el usuario, y cortarlas aquí
rompería la subida al espacio de trabajo. Los WebSockets tienen su propio tope
de trama en el servidor vendido.
"""

import json

from fastapi import HTTPException

MAX_BYTES_CUERPO = 32 * 1024 * 1024
DETALLE_413 = "cuerpo de la petición demasiado grande"
# Con un screenshot o dos pegados como data URL en base64 un mensaje pesa unos
# pocos MB: 32 MiB es holgado para eso y aun así acota lo que se guarda en RAM.

_SIN_TOPE = (b"multipart/", b"application/octet-stream")


class _CuerpoDemasiadoGrande(HTTPException):
    """HTTPException a propósito: FastAPI convierte en un 400 «error al leer el
    cuerpo» cualquier otra excepción que salga de `receive`, pero deja pasar
    las HTTPException y el 413 llega al cliente tal cual."""

    def __init__(self) -> None:
        super().__init__(status_code=413, detail=DETALLE_413)


def _cabecera(scope, nombre: bytes) -> bytes | None:
    for clave, valor in scope.get("headers", ()):
        if clave.lower() == nombre:
            return valor
    return None


async def _responder_413(send) -> None:
    cuerpo = json.dumps({"detail": DETALLE_413}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(cuerpo)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": cuerpo})


class LimiteCuerpo:
    def __init__(self, app, maximo: int | None = None) -> None:
        self.app = app
        self.maximo = MAX_BYTES_CUERPO if maximo is None else maximo

    def _aplica(self, scope) -> bool:
        if scope["type"] != "http":
            return False
        tipo = (_cabecera(scope, b"content-type") or b"").lower()
        return not tipo.startswith(_SIN_TOPE)

    async def __call__(self, scope, receive, send):
        if not self._aplica(scope):
            await self.app(scope, receive, send)
            return
        declarado = _cabecera(scope, b"content-length")
        if (
            declarado is not None
            and declarado.isdigit()
            and int(declarado) > self.maximo
        ):
            await _responder_413(send)
            return

        leidos = 0
        respondido = False

        async def receive_acotado():
            nonlocal leidos
            mensaje = await receive()
            if mensaje["type"] == "http.request":
                leidos += len(mensaje.get("body", b""))
                if leidos > self.maximo:
                    raise _CuerpoDemasiadoGrande
            return mensaje

        async def send_visto(mensaje):
            nonlocal respondido
            if mensaje["type"] == "http.response.start":
                respondido = True
            await send(mensaje)

        try:
            await self.app(scope, receive_acotado, send_visto)
        except _CuerpoDemasiadoGrande:
            if not respondido:
                await _responder_413(send)
