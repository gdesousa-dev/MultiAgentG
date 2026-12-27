"""The product's own server in a process of its own, driven over HTTP.

`Servidor` runs `mag server` on a free loopback port and over a state folder of
the test, and can stop it and start it again over the same state and port. `CerebroFalso` is the only thing that is
not real: a loopback HTTP server, compatible with OpenAI, that answers what the
test scripted. Every turn takes the asynchronous path of the product, which is
the one a person's conversation takes: the run loop holds the conversation
while its tools run in other threads.

Nothing here waits without a deadline: a turn that hangs fails with the state
it stayed in and the stacks of the server, which say who waits for whom.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

from tests.multiagentg.plazos import MARGEN_S, PLAZO_HOLGADO_S, PLAZO_PROCESO_S
from tests.multiagentg.process_probe import is_running

RAIZ = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32
#: How often a wait looks again.
PULSO_S = 0.1
#: The states a turn does not come back from by itself.
FALLIDOS = ("error", "stuck")
ESPERA_CONFIRMACION = "waiting_for_confirmation"

#: `mag server` with a second thread that obeys two files of its folder: `stack`
#: writes the stack of every thread to its log, and `stop` asks for the graceful
#: exit the product has. Not its standard input: on Windows a program started by
#: the server inherits it, and one that looks at a pipe another thread is reading
#: waits for that read.
ARRANQUE = """
import faulthandler
import sys
import threading
import time
from pathlib import Path

from multiagentg.infrastructure.agent_server import relevo
from multiagentg.presentation.cli import main

ordenes = Path(sys.argv[1])


def atender_ordenes():
    while True:
        if (ordenes / "stack").exists():
            faulthandler.dump_traceback(all_threads=True)
            (ordenes / "stack").unlink()
        if (ordenes / "stop").exists():
            relevo.solicitar_salida()
        time.sleep(0.1)


threading.Thread(target=atender_ordenes, daemon=True).start()
sys.exit(main(["server", "--port", sys.argv[2]]))
"""

#: What the brain says at one point of a turn: a text ends the turn, a list
#: asks for those tools, all in the same answer.
Paso = str | list[tuple[str, dict[str, Any]]]


class CerebroFalso:
    """A brain that follows a script, one list of answers per user message."""

    def __init__(self) -> None:
        self.guion: dict[str, list[Paso]] = {}
        #: The messages of each request, for whoever asks what the brain saw.
        self.pedidos: list[list[dict[str, Any]]] = []
        cerebro = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                del format, args

            def do_POST(self) -> None:
                largo = int(self.headers.get("Content-Length", 0))
                pedido = json.loads(self.rfile.read(largo) or b"{}")
                cuerpo = json.dumps(cerebro.responder(pedido)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.url = f"http://127.0.0.1:{self._servidor.server_address[1]}/v1"
        threading.Thread(target=self._servidor.serve_forever, daemon=True).start()

    def cerrar(self) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

    def _paso(self, mensajes: list[dict[str, Any]]) -> Paso:
        """The next answer: as many as the assistant gave since the user spoke."""
        ultimo = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        texto = json.dumps(mensajes[ultimo].get("content")) if ultimo >= 0 else ""
        dados = sum(m.get("role") == "assistant" for m in mensajes[ultimo + 1 :])
        for clave, pasos in self.guion.items():
            if clave in texto and dados < len(pasos):
                return pasos[dados]
        return "nothing else to do"

    def responder(self, pedido: dict[str, Any]) -> dict[str, Any]:
        mensajes = pedido.get("messages", [])
        self.pedidos.append(mensajes)
        paso = self._paso(mensajes)
        mensaje: dict[str, Any] = {"role": "assistant", "content": paso}
        if not isinstance(paso, str):
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_{len(self.pedidos)}_{i}",
                        "type": "function",
                        "function": {
                            "name": nombre,
                            "arguments": json.dumps(argumentos),
                        },
                    }
                    for i, (nombre, argumentos) in enumerate(paso)
                ],
            }
        return {
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "scripted",
            "choices": [
                {
                    "index": 0,
                    "message": mensaje,
                    "finish_reason": "stop" if isinstance(paso, str) else "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }


def crear(fichero: Path, texto: str) -> tuple[str, dict[str, Any]]:
    """The call that creates this file with the agent's editor."""
    return "file_editor", {
        "command": "create",
        "path": str(fichero),
        "file_text": texto,
    }


def cambiar(fichero: Path, viejo: str, nuevo: str) -> tuple[str, dict[str, Any]]:
    """The call that replaces a text of this file with the agent's editor."""
    return "file_editor", {
        "command": "str_replace",
        "path": str(fichero),
        "old_str": viejo,
        "new_str": nuevo,
    }


def ejecutar(comando: str) -> tuple[str, dict[str, Any]]:
    """The call that runs this command in the agent's terminal."""
    return "terminal", {"command": comando}


def _marca_de_inicio(testigo: Path) -> Path:
    return testigo.with_suffix(".started")


def ha_empezado(testigo: Path) -> bool:
    """Whether the command of `esperar_a` has started."""
    marca = _marca_de_inicio(testigo)
    return marca.exists() and marca.read_text(encoding="utf-8") != ""


def sigue(testigo: Path) -> bool:
    """Whether the command of `esperar_a`, once started, is still running."""
    pid = int(_marca_de_inicio(testigo).read_text(encoding="utf-8"))
    return is_running(pid, time.time())


def esperar_a(testigo: Path) -> tuple[str, dict[str, Any]]:
    """The call of a command that lasts until the test removes this file.

    It writes without pause, so that the terminal does not give it up for idle,
    and says it has started with a file beside it (`ha_empezado`).
    It is written so that any shell of the terminal understands it: an
    interpreter on the path and a script, with no quotes and no loop.
    """
    testigo.write_text("", encoding="utf-8")
    programa = testigo.with_suffix(".py")
    programa.write_text(
        "import os, pathlib, time\n"
        f"marca = pathlib.Path({str(_marca_de_inicio(testigo))!r})\n"
        "marca.write_text(str(os.getpid()))\n"
        f"while pathlib.Path({str(testigo)!r}).exists():\n"
        f"    print('working', flush=True); time.sleep({PULSO_S})\n",
        encoding="utf-8",
    )
    return ejecutar(f"python {programa.as_posix()}")


def repo_con_commit(carpeta: Path) -> Path:
    """A project as a person has it: a git repository with one commit."""
    carpeta.mkdir(parents=True)
    (carpeta / "README.md").write_text("project\n", encoding="utf-8")
    identidad = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for orden in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", *identidad, *orden], cwd=carpeta, check=True)
    return carpeta


class Servidor:
    """The real server over a state folder, and the client that drives it."""

    def __init__(self, datos: Path, cerebro: CerebroFalso) -> None:
        self.datos = datos
        self.registro = datos / "server.log"
        self._casa = datos / "home"
        self._casa.mkdir(parents=True)
        (self._casa / "brains.toml").write_text(
            'default_profile = "scripted"\n[[profiles]]\nname = "scripted"\n'
            f'kind = "openai_compatible"\nbase_url = "{cerebro.url}"\n'
            'model = "scripted"\nband = "A"\napi_key_env = ""\n',
            encoding="utf-8",
        )
        # One port for every start: a conversation keeps the address of its
        # model, which is this same server.
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self._puerto = s.getsockname()[1]
        self._proceso: subprocess.Popen[bytes] | None = None
        self._cliente: httpx.Client | None = None

    # --- The process ---------------------------------------------------------

    def arrancar(self) -> None:
        (self.datos / "stop").unlink(missing_ok=True)
        entorno = dict(os.environ)
        entorno["PYTHONPATH"] = os.pathsep.join(
            [str(RAIZ / "src"), str(RAIZ / "vendor")]
        )
        for variable in ("MULTIAGENTG_HOME", "HOME", "USERPROFILE"):
            entorno[variable] = str(self._casa)
        entorno["PATH"] = os.pathsep.join(
            [str(Path(sys.executable).parent), entorno.get("PATH", "")]
        )
        # The ones the product decides for itself, whoever runs the suite.
        for variable in ("OH_PERSISTENCE_DIR", "OH_SECRET_KEY"):
            entorno.pop(variable, None)
        entorno["MAG_AUTH_TOKEN"] = TOKEN
        with self.registro.open("a", encoding="utf-8") as registro:
            self._proceso = subprocess.Popen(
                [sys.executable, "-c", ARRANQUE, str(self.datos), str(self._puerto)],
                cwd=self.datos,
                env=entorno,
                stdin=subprocess.DEVNULL,
                stdout=registro,
                stderr=registro,
            )
        self._cliente = httpx.Client(
            base_url=f"http://127.0.0.1:{self._puerto}",
            timeout=PLAZO_HOLGADO_S,
            trust_env=False,
            headers={"authorization": f"Bearer {TOKEN}", "X-Session-API-Key": TOKEN},
        )
        self.esperar(self._contesta, "the server to answer", PLAZO_PROCESO_S)

    def parar(self) -> None:
        """Stop it as a person does; the state stays for the next start."""
        if self._cliente is not None:
            self._cliente.close()
            self._cliente = None
        if self._proceso is None:
            return
        proceso, self._proceso = self._proceso, None
        (self.datos / "stop").touch()
        try:
            proceso.wait(PLAZO_HOLGADO_S)
        except subprocess.TimeoutExpired:
            pila = self._pila()
            proceso.kill()
            proceso.wait()
            raise AssertionError(f"the server did not stop:\n{pila}") from None

    def _contesta(self) -> bool:
        assert self._proceso is not None
        assert self._proceso.poll() is None, self._final_del_registro()
        try:
            return self.cliente.get("/api/server_info").status_code == 200
        except httpx.HTTPError:
            return False

    def _final_del_registro(self) -> str:
        return self.registro.read_text(encoding="utf-8", errors="replace")[-12000:]

    def _pila(self) -> str:
        """The log of the server with the stack of each of its threads."""
        orden = self.datos / "stack"
        orden.touch()
        limite = time.monotonic() + MARGEN_S
        while orden.exists() and time.monotonic() < limite:
            time.sleep(PULSO_S)
        return self._final_del_registro()

    # --- The client ----------------------------------------------------------

    @property
    def cliente(self) -> httpx.Client:
        assert self._cliente is not None, "the server is not running"
        return self._cliente

    def esperar(
        self, listo: Callable[[], Any], que: str, plazo: float = PLAZO_HOLGADO_S
    ) -> Any:
        """What `listo` says once it says something, or the failure explained."""
        limite = time.monotonic() + plazo
        while time.monotonic() < limite:
            valor = listo()
            if valor:
                return valor
            time.sleep(PULSO_S)
        raise AssertionError(f"waited {plazo} s for {que}\n{self._pila()}")

    def pedir(self, metodo: str, ruta: str, cuerpo: Any = None) -> Any:
        try:
            respuesta = self.cliente.request(metodo, ruta, json=cuerpo)
        except httpx.TimeoutException:
            raise AssertionError(
                f"no answer to {metodo} {ruta} in {PLAZO_HOLGADO_S} s\n{self._pila()}"
            ) from None
        assert respuesta.is_success, (
            f"{metodo} {ruta}: {respuesta.status_code} {respuesta.text}"
        )
        return respuesta.json() if respuesta.content else None

    def nueva_conversacion(self, carpeta: Path) -> str:
        perfiles = self.pedir("GET", "/api/agent-profiles")["profiles"]
        cuerpo = {
            "agent_profile_id": perfiles[0]["id"],
            "workspace": {"working_dir": str(carpeta)},
        }
        return self.pedir("POST", "/api/conversations", cuerpo)["id"]

    def decir(self, conversacion: str, texto: str) -> None:
        """Send a message and let the agent work on it."""
        cuerpo = {
            "role": "user",
            "content": [{"type": "text", "text": texto}],
            "run": True,
        }
        self.pedir("POST", f"/api/conversations/{conversacion}/events", cuerpo)

    def contestar(self, conversacion: str, aceptar: bool) -> None:
        self.pedir(
            "POST",
            f"/api/conversations/{conversacion}/events/respond_to_confirmation",
            {"accept": aceptar, "reason": "" if aceptar else "not this one"},
        )

    def estado(self, conversacion: str) -> str:
        return self.pedir("GET", f"/api/conversations/{conversacion}")[
            "execution_status"
        ]

    def eventos_de(self, conversacion: str, clase: str) -> list[dict[str, Any]]:
        """The events of one kind among the last hundred, in order."""
        ruta = f"/api/conversations/{conversacion}/events/search"
        ultimos = self.pedir("GET", ruta + "?limit=100&sort_order=TIMESTAMP_DESC")
        return [e for e in reversed(ultimos["items"]) if e.get("kind") == clase]

    def respuestas(self, conversacion: str) -> int:
        """How many texts the agent has closed a turn with."""
        return sum(
            evento.get("source") == "agent"
            for evento in self.eventos_de(conversacion, "MessageEvent")
        )

    def turno(self, conversacion: str, texto: str) -> int:
        """A whole turn, approving what it asks; how many times it asked."""
        antes = self.respuestas(conversacion)
        self.decir(conversacion, texto)
        return self.acabar(conversacion, antes)

    def acabar(self, conversacion: str, antes: int) -> int:
        """Approve until the agent closes the turn with one more text."""
        contestadas: set[str] = set()

        def cerrado() -> bool:
            estado = self.estado(conversacion)
            if estado == ESPERA_CONFIRMACION:
                # The state can still say it waits right after the answer: each
                # question is answered once.
                pregunta = self.eventos_de(conversacion, "ActionEvent")[-1]["id"]
                if pregunta not in contestadas:
                    contestadas.add(pregunta)
                    self.contestar(conversacion, True)
            return estado in FALLIDOS or (
                estado == "finished" and self.respuestas(conversacion) > antes
            )

        self.esperar(cerrado, f"the turn to end ({conversacion})")
        assert self.estado(conversacion) == "finished", self._final_del_registro()
        return len(contestadas)

    # --- The undo history ----------------------------------------------------

    def pasos(self, conversacion: str) -> dict[str, Any]:
        return self.pedir("GET", f"/api/deshacer/pasos?conversation={conversacion}")

    def deshacer(self, conversacion: str) -> dict[str, Any]:
        cuerpo = {"conversation": conversacion}
        return self.pedir("POST", "/api/deshacer/deshacer", cuerpo)

    def rehacer(self, conversacion: str) -> dict[str, Any]:
        cuerpo = {"conversation": conversacion}
        return self.pedir("POST", "/api/deshacer/rehacer", cuerpo)
