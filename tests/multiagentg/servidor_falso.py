"""Servidor HTTP falso con la API de OpenAI, en 127.0.0.1, solo para los tests.

Habla `GET /v1/models` y `POST /v1/chat/completions` por un socket de verdad:
el código de producción lo llama por HTTP igual que llamaría a un proveedor.
Lo único falso es quien contesta. Lo que contesta lo decide cada test con
`responder(prompt) -> Respuesta`, y cada petición queda anotada en `peticiones`.
"""

import json
import socket
import threading
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Self

from multiagentg.application.bench.suite import BenchTask


def calentar_litellm() -> None:
    """Construye ya el esquema pydantic de litellm, con sus avisos silenciados.

    La primera respuesta que litellm construye en un proceso emite un
    `UserWarning` de pydantic (un TypedDict con `ReadOnly`). La configuración de
    pytest convierte los avisos en errores, y esa primera petición de un test
    acabaría en fallo por algo ajeno al código probado; con el esquema ya
    construido, las siguientes no avisan.
    """
    import litellm

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        litellm.ModelResponse()


calentar_litellm()


@dataclass(frozen=True, slots=True)
class Respuesta:
    """Qué contesta el servidor a un chat: texto con estado 200, o un error.

    `tool_calls` es la respuesta nativa de la API (P-066): una lista de
    `{"id", "type": "function", "function": {"name", "arguments"}}`, con los
    argumentos todavía en texto. Viaja en `message.tool_calls`; sin ella el
    modelo contesta solo texto.
    """

    texto: str = ""
    estado: int = 200
    retraso_s: float = 0.0
    tool_calls: tuple[dict[str, object], ...] = ()
    #: Lo que el proveedor falso cuenta en `usage` (P-115). None es el uso
    #: pequeño de siempre (prompt, completion y total); un dict viaja tal cual,
    #: así cada test declara los campos que le importan y comprueba que los
    #: que no están no se inventan; `{}` es un proveedor que no dice nada de
    #: tokens, que también existe.
    uso: dict[str, object] | None = None


@dataclass(slots=True)
class Peticion:
    metodo: str
    ruta: str
    autorizacion: str
    cuerpo: dict[str, object] = field(default_factory=dict)
    #: Las cabeceras de un chat, con sus nombres en minúsculas.
    cabeceras: dict[str, str] = field(default_factory=dict)


def ok(texto: str) -> Respuesta:
    return Respuesta(texto=texto)


def como_nativa(reference: str) -> Respuesta:
    """La respuesta de una tarea con herramientas (P-066).

    La `reference` de una tarea nativa es ya la forma exacta en que la API
    entrega `message.tool_calls`, así que se contesta con ella y el bench puntua
    sobre las llamadas, no sobre el texto.
    """
    return Respuesta(tool_calls=tuple(json.loads(reference)))


def segun_tarea(tarea: BenchTask) -> Respuesta:
    """Lo que un servidor falso contesta a una tarea del bench (P-066).

    Una tarea con herramientas se contesta con su `reference` nativa; las demás,
    con el texto de siempre. Es la respuesta "correcta" de cualquier tarea.
    """
    if tarea.tools:
        return como_nativa(tarea.reference)
    return ok(tarea.reference)


def mensajes_de(peticion: Peticion) -> list[dict[str, object]]:
    """Los `messages` del cuerpo de una petición anotada; vacío si no los trae."""
    crudo = peticion.cuerpo.get("messages")
    if not isinstance(crudo, list):
        return []
    return [m for m in crudo if isinstance(m, dict)]


def prompt_de(peticion: Peticion) -> str:
    """El contenido del último mensaje de una petición anotada: su prompt."""
    mensajes = mensajes_de(peticion)
    contenido = mensajes[-1].get("content") if mensajes else None
    return contenido if isinstance(contenido, str) else ""


def tools_de(peticion: Peticion) -> list[dict[str, object]]:
    """Las `tools` del cuerpo de una petición anotada; vacío si no las trae."""
    herramientas = peticion.cuerpo.get("tools")
    if not isinstance(herramientas, list):
        return []
    return [h for h in herramientas if isinstance(h, dict)]


def puerto_libre() -> int:
    """Un puerto en el que, en este instante, no escucha nadie."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sonda:
        sonda.bind(("127.0.0.1", 0))
        return sonda.getsockname()[1]


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        """Un cliente que se cansa y cuelga no es un error del servidor falso."""


class ServidorFalso:
    def __init__(
        self,
        *,
        modelos: tuple[str, ...] = ("modelo-a",),
        responder: Callable[[str], Respuesta] | None = None,
        clave: str | None = None,
        estado_modelos: int = 200,
        cuerpo_modelos: bytes | None = None,
        retraso_modelos_s: float = 0.0,
        redireccion_modelos: str | None = None,
    ) -> None:
        self.modelos = modelos
        self.responder = responder or (lambda prompt: ok("hola"))
        self.clave = clave
        self.estado_modelos = estado_modelos
        self.cuerpo_modelos = cuerpo_modelos
        self.retraso_modelos_s = retraso_modelos_s
        self.redireccion_modelos = redireccion_modelos
        self.peticiones: list[Peticion] = []
        #: Se activa al cerrar: las respuestas retenidas por un retraso se sueltan
        #: entonces, así un retraso largo (P-102) no deja hilos dormidos.
        self.cierre = threading.Event()
        servidor = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, format, *args) -> None:
                return None

            def _enviar(self, estado: int, cuerpo: bytes = b"") -> None:
                self.send_response(estado)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def _autorizado(self) -> bool:
                if servidor.clave is None:
                    return True
                return self.headers.get("Authorization") == f"Bearer {servidor.clave}"

            def do_GET(self) -> None:
                servidor.peticiones.append(
                    Peticion("GET", self.path, self.headers.get("Authorization", ""))
                )
                if servidor.retraso_modelos_s:
                    servidor.cierre.wait(servidor.retraso_modelos_s)
                if servidor.redireccion_modelos:
                    self.send_response(302)
                    self.send_header("Location", servidor.redireccion_modelos)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if not self._autorizado():
                    self._enviar(401, b'{"error": "clave"}')
                    return
                if self.path.rstrip("/") != "/v1/models":
                    self._enviar(404, b'{"error": "no existe"}')
                    return
                if servidor.estado_modelos != 200:
                    self._enviar(servidor.estado_modelos, b"{}")
                    return
                if servidor.cuerpo_modelos is not None:
                    self._enviar(200, servidor.cuerpo_modelos)
                    return
                datos = [{"id": m, "object": "model"} for m in servidor.modelos]
                self._enviar(
                    200, json.dumps({"object": "list", "data": datos}).encode()
                )

            def do_POST(self) -> None:
                largo = int(self.headers.get("Content-Length", 0))
                cuerpo = json.loads(self.rfile.read(largo) or b"{}")
                servidor.peticiones.append(
                    Peticion(
                        "POST",
                        self.path,
                        self.headers.get("Authorization", ""),
                        cuerpo,
                        {k.lower(): v for k, v in self.headers.items()},
                    )
                )
                if self.path != "/v1/chat/completions":
                    self._enviar(404, b"{}")
                    return
                if not self._autorizado():
                    self._enviar(401, b'{"error": "clave"}')
                    return
                prompt = cuerpo["messages"][-1]["content"]
                respuesta = servidor.responder(prompt)
                if respuesta.retraso_s:
                    servidor.cierre.wait(respuesta.retraso_s)
                if respuesta.estado != 200:
                    self._enviar(respuesta.estado, b'{"error": "fallo simulado"}')
                    return
                uso = respuesta.uso
                if uso is None:
                    uso = {
                        "prompt_tokens": 1,
                        "completion_tokens": 1,
                        "total_tokens": 2,
                    }
                completado = {
                    "id": "chatcmpl-falso",
                    "object": "chat.completion",
                    "created": 1,
                    "model": cuerpo.get("model", ""),
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": respuesta.texto,
                                **(
                                    {"tool_calls": list(respuesta.tool_calls)}
                                    if respuesta.tool_calls
                                    else {}
                                ),
                            },
                            "finish_reason": (
                                "tool_calls" if respuesta.tool_calls else "stop"
                            ),
                        }
                    ],
                }
                if uso:
                    completado["usage"] = uso
                self._enviar(200, json.dumps(completado).encode())

        self._http = _Servidor(("127.0.0.1", 0), Manejador)
        self._hilo = threading.Thread(
            target=self._http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )

    @property
    def puerto(self) -> int:
        return self._http.server_address[1]

    @property
    def url(self) -> str:
        """La base_url que se pone en brains.toml (termina en /v1)."""
        return f"http://127.0.0.1:{self.puerto}/v1"

    def chats(self) -> list[Peticion]:
        return [p for p in self.peticiones if p.metodo == "POST"]

    def __enter__(self) -> Self:
        self._hilo.start()
        return self

    def __exit__(self, *exc) -> None:
        self.cierre.set()
        self._http.shutdown()
        self._http.server_close()
        self._hilo.join(timeout=5)
