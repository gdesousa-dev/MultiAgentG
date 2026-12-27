"""The relay restart: how a change of `[server]` reaches the server that runs (B-15).

Layer: infrastructure. It lives with the mount of the vendored server, and it
answers one question: a knob is persisted —how does the server that is already
listening learn it, without anyone typing `mag server` again?

Three decisions, each taken from what the product already does:

**The credentials stay in the process that has them.** The session token and the
approval credential arrive once, on a pipe, and are never written anywhere
(P-075). A restart therefore is not a second `mag server` started by whoever
types the command: that process has no token, and minting one in silence would
leave `/v1` unusable and the window's session dead (P-016). So the restart
belongs to the RUNNING SERVER: it spawns its own replacement, hands it the two
credentials it holds over the same private channel the launcher used
(`infrastructure/canal_token.py`), and then exits. The replacement is a real new
process —new pid, a fresh app, the persisted knobs read again at boot— and the
credentials never leave memory.

**The predecessor lets go of the port before the replacement binds it.** One
marker in the child's environment, `MAG_RELEVO=<port>`, tells the replacement to
wait for that port to stop answering `/api/server_info` —the public probe the
window already makes (`desktop-tauri/src/motor.rs`)— with a bounded wait. The
marker carries a number and no credential, and it is the only thing the child
needs to know about a handover.

**Only the person who changed the knob asks for a restart.** The server writes
one small record at boot, `motor.json` in the state folder, with its pid, port,
the run id it publishes and a nonce it keeps in memory. The command that asks for
a restart must present that nonce, over loopback, like every other request of
this product: without it the route answers 400. The record holds no credential
and the route answers with the new run id and nothing else.

What the run id is for: `GET /api/server_info` publishes it, so a caller can tell
one run of the server from the next without reading the pid of another process,
and the command that changed the knob can say —having measured it— that the
previous process died and a new one is answering.
"""

import contextlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast
from urllib.error import URLError

#: Aliased so the name is not the one the restart route needs for its own
#: `Request`: FastAPI decides from the annotation where a body comes from, and
#: two `Request` in one module is one name too many.
from urllib.request import Request as PedidoHTTP
from urllib.request import urlopen

from multiagentg.infrastructure.logs import bitacora

#: The name of the boot record, in the state folder next to `prefs.toml`.
NOMBRE_DEL_FICHERO = "motor.json"

#: The marker that makes a fresh server a replacement: its value is the port of
#: the run being replaced, which is the port it must wait for.
MARCA = "MAG_RELEVO"

#: How long a replacement waits for its predecessor to let go of the port, in
#: seconds. A graceful shutdown of a server a browser holds open takes seconds;
#: a minute is far past that, and past it the replacement binds anyway and fails
#: with the product's own reason instead of hanging forever.
ESPERA_S = 60.0

#: The interval of that wait, and of the wait for the new run, in seconds.
SONDEO_S = 0.25

#: How long a server that was asked to leave waits for its open connections, in
#: seconds. The replacement also waits for the lock of the state folder, which
#: its predecessor frees when it ends: a stream a browser keeps open must not
#: outlast `ESPERA_S`.
DRENAJE_S = 30

#: The same wait when nobody takes over: a server that is only being stopped.
DRENAJE_AL_PARAR_S = 10

#: How long a server that was asked to leave may still be a process, in seconds.
#: Under `ESPERA_S`, which is what its replacement waits for the state folder.
SALIDA_S = 50.0

#: How long the process may outlive the end of its server, in seconds. What is
#: left by then is a thread nobody can interrupt, typically the one waiting for
#: a model to answer: its conversation is already paused and closed.
REMATE_S = 5.0

#: How long the caller waits for the new run to answer, in seconds: the handover
#: above plus the boot of a whole server, for which the window waits 180 s.
ESPERA_ARRANQUE_S = ESPERA_S + 180.0

#: The route that asks for a restart. Loopback only, like every route of this
#: product; the nonce is what makes the request the one this machine asked for.
RUTA = "/api/motor/reiniciar"

#: The route a caller reads to tell one run from the next. Public, like the one
#: the window polls to know the server is ready.
RUTA_DE_INFO = "/api/server_info"


class RelevoError(RuntimeError):
    """A restart that could not be asked for, or that did not happen."""


@dataclass(frozen=True, slots=True)
class Reinicio:
    """How a restart request ended, with the evidence that goes with it.

    `estado` is one of `reiniciado`, `sin-servidor` or `registro-ajeno`;
    `arranque` is the run id now serving the port —empty when nothing answers—,
    which is the only thing that says "this is another process" without reading
    a pid that belongs to another process.
    """

    estado: str
    arranque: str = ""
    anterior: str = ""


@dataclass(frozen=True, slots=True)
class Registro:
    """What one run of the server declares about itself at boot.

    `arranque` is the run id: eight hexadecimal characters from `secrets`, which
    `/api/server_info` publishes and a caller compares. It is not a credential
    and it is not stored in a second place: it is how one says "this is another
    process" without reading a pid that belongs to another process.

    `instancia` and `carpeta` are of the per-user service only (spec 028): the
    UUID of the service this run belongs to, which is not a secret, and its
    absolute state folder. A foreground server leaves both empty.
    """

    pid: int
    port: int
    host: str
    nonce: str
    arranque: str
    instancia: str = ""
    carpeta: str = ""


# --- The record on disk ------------------------------------------------------


def _ruta(carpeta: str | Path | None) -> Path:
    """The record's path: the state folder, where `prefs.toml` already lives."""
    from multiagentg.infrastructure import doctor

    base = Path(carpeta).expanduser() if carpeta else doctor.default_state_dir()
    return base / NOMBRE_DEL_FICHERO


def escribir(
    carpeta: str | Path | None, port: int, host: str, instancia: str = ""
) -> Registro:
    """Write this run's record and answer with it, nonce and run id included.

    Written atomically, and left for its owner only: the nonce is not a
    credential, but it is what lets a request restart the server, and a file
    another user can read is a file another user can ask with.
    """
    registro = Registro(
        pid=os.getpid(),
        port=int(port),
        host=str(host),
        nonce=secrets.token_hex(16),
        arranque=secrets.token_hex(4),
        instancia=instancia,
        carpeta=str(_ruta(carpeta).parent.resolve()) if instancia else "",
    )
    carga = {
        "version": 1,
        "pid": registro.pid,
        "port": registro.port,
        "host": registro.host,
        "nonce": registro.nonce,
        "arranque": registro.arranque,
    }
    if instancia:
        carga |= {"instancia": registro.instancia, "carpeta": registro.carpeta}
    ruta = _ruta(carpeta)
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_name(f"{ruta.name}.{registro.pid}.tmp")
        descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as fichero:
            fichero.write(json.dumps(carga, ensure_ascii=False, indent=2))
        os.chmod(temporal, 0o600)
        os.replace(temporal, ruta)
    except OSError:
        # A record that cannot be written is a server that no command can
        # restart: it still starts, and `mag server set` says so instead of
        # pretending there is nothing to restart.
        pass
    return registro


def leer(carpeta: str | Path | None = None) -> Registro | None:
    """The record of the last boot, or None when there is none.

    A file that is not there, that is not a JSON object, or that is missing one
    of the fields is read as no record: a corrupt file must not stop the command,
    and a half record cannot identify a run anyway.
    """
    try:
        texto = _ruta(carpeta).read_text(encoding="utf-8-sig")
    except OSError:
        return None
    try:
        datos = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(datos, dict):
        return None
    try:
        return Registro(
            pid=int(datos["pid"]),
            port=int(datos["port"]),
            host=str(datos["host"]),
            nonce=str(datos["nonce"]),
            arranque=str(datos["arranque"]),
            instancia=str(datos.get("instancia", "")),
            carpeta=str(datos.get("carpeta", "")),
        )
    except KeyError, TypeError, ValueError:
        return None


def borrar(carpeta: str | Path | None = None) -> None:
    """Forget the record: it named a run that is not there any more."""
    with contextlib.suppress(OSError):
        _ruta(carpeta).unlink()


# --- The handover, server side ----------------------------------------------

#: `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`, by value: the names only exist
#: on Windows, and the flags are also checked on the other platforms.
_DETACHED_FLAGS = 0x0000_0008 | 0x0000_0200


def detached_launch(
    env: Mapping[str, str], platform: str = sys.platform
) -> dict[str, Any]:
    """What `Popen` needs to launch a worker of the per-user service.

    On POSIX the worker leads its own session, hence its own process group. On
    Windows it has no console, and there the `python.exe` of a virtual
    environment is a launcher that starts the real interpreter as its child: a
    child without a console gets a visible one, and it has another pid. So the
    real interpreter is started directly and told which environment it belongs
    to, which is what `multiprocessing` does.
    """
    if platform != "win32":
        return {"env": dict(env), "start_new_session": True}
    options: dict[str, Any] = {"env": dict(env), "creationflags": _DETACHED_FLAGS}
    interpreter = getattr(sys, "_base_executable", None) or sys.executable
    if os.path.normcase(interpreter) != os.path.normcase(sys.executable):
        options["executable"] = interpreter
        options["env"]["__PYVENV_LAUNCHER__"] = sys.executable
    return options


def _orden_del_relevo(registro: Registro) -> list[str]:
    """The command line of the replacement: the same one the window starts.

    The entry point is the product's own
    (`multiagentg.presentation.cli server`), the same module and the same
    arguments `desktop-tauri/src/motor.rs` uses, with the port and the host of
    the run being replaced. `--data-dir` is deliberately absent: the replacement
    inherits the environment, and `OH_PERSISTENCE_DIR` already points at the
    folder this run used (P-027), so a handover cannot move the store.

    The worker of the per-user service (spec 028) is the exception: its folder
    and its instance are how `mag service` recognises it, so the replacement
    carries the same two.
    """
    orden = [
        sys.executable,
        "-m",
        "multiagentg.presentation.cli",
        "server",
        "--port",
        str(registro.port),
        "--host",
        registro.host,
    ]
    if registro.instancia:
        orden += ["--data-dir", registro.carpeta]
        orden += ["--daemon-instance", registro.instancia]
    return orden


@contextlib.contextmanager
def _destino_de_la_salida(salida_a: Path | None):
    """Where the replacement writes its output, and for how long.

    Without a file it is DEVNULL; with one, a file opened in append. If nobody
    read that file, the server would stop the moment it wrote a line to it --
    the same reason the window hands it a log-- so the file stays open until the
    frame has been handed over and the replacement is on its feet.
    """
    if salida_a is None:
        yield subprocess.DEVNULL
        return
    with contextlib.suppress(OSError):
        salida_a.parent.mkdir(parents=True, exist_ok=True)
    with open(salida_a, "a", encoding="utf-8", errors="replace") as archivo:
        yield archivo


#: Who has to know the pid of a replacement before it is one. The per-user
#: service installs its own (spec 028); a foreground server has nobody to tell.
_ANUNCIAR: list[Callable[[int], None]] = []


def anunciar_con(anunciar: Callable[[int], None]) -> None:
    """Call `anunciar` with the pid of each replacement this process launches."""
    _ANUNCIAR.append(anunciar)


def lanzar_relevo(
    registro: Registro,
    token: str,
    aprobacion: str,
    entorno: dict[str, str] | None = None,
    salida_a: Path | None = None,
) -> int:
    """Spawn the replacement and hand it the credentials over the pipe.

    The frame is written with `canal_token.write`'s own bytes, which is the
    launcher side of the channel the product already has: the two credentials go
    to the child's standard input and nowhere else, and the pipe closes right
    after, exactly as when the window starts the server.

    Answers with the pid of the new process.
    """
    from multiagentg.infrastructure import canal_token

    base = dict(os.environ if entorno is None else entorno)
    base[MARCA] = str(registro.port)
    # The server works from its state folder, and `-m` looks for modules in the
    # current one first: what somebody left there is not the product.
    base["PYTHONSAFEPATH"] = "1"
    opciones: dict[str, Any] = {"env": base}
    if registro.instancia:
        # Launched as `mag service start` launches it, so that stopping it later
        # reaches it the same way, and with the same log.
        opciones = detached_launch(base)
        salida_a = salida_a or bitacora.del_servicio(registro.carpeta)
    elif sys.platform == "win32":
        # CREATE_NO_WINDOW: the replacement has no window of its own, whatever
        # the console of the process that died was doing (the window of the
        # product spawns the server the same way, `motor.rs`).
        opciones["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with _destino_de_la_salida(salida_a) as destino:
        hijo = subprocess.Popen(
            _orden_del_relevo(registro),
            stdin=subprocess.PIPE,
            stdout=destino,
            stderr=subprocess.STDOUT,
            **opciones,
        )
        # `stdin=PIPE` hands a buffered writer; the parameter of the frame's
        # writer asks for `BinaryIO`, which the stubs type as a union with None.
        # The cast states what the pipe already is, and a pipe that is not there
        # is an OSError of the write, which is handled below.
        # Announced first: whoever stops the service must find the replacement
        # even if the command that asked for it is not there any more, so one
        # that cannot be announced gets no credentials and does not take over.
        try:
            for anunciar in _ANUNCIAR:
                anunciar(hijo.pid)
            canal_token.write(cast("BinaryIO", hijo.stdin), token, aprobacion)
        except Exception:
            hijo.kill()
            raise
    return hijo.pid


def esperar_relevo(entorno: Any, stream=None, espera_s: float = ESPERA_S) -> bool:
    """The replacement's wait: nothing binds until the port stops answering.

    Only for a child born with the marker: a `mag server` a person typed has no
    predecessor to wait for and starts immediately. The wait measures the PUBLIC
    probe —`GET /api/server_info`— which is the same one the window polls, so it
    observes content and never a fixed time: it ends when that route stops
    answering, or when `espera_s` runs out, and either way it says which.

    Answers True when the port stopped answering, False when the wait ran out
    with the port still answering.
    """
    puerto = _puerto_del_relevo(entorno)
    if puerto is None:
        return False
    url = f"http://127.0.0.1:{puerto}{RUTA_DE_INFO}"
    plazo = time.monotonic() + espera_s
    while time.monotonic() < plazo:
        if responde(url):
            time.sleep(SONDEO_S)
            continue
        return True
    if stream is not None:
        with contextlib.suppress(Exception):
            stream.write(
                f"Aviso: el servidor anterior no soltó el puerto {puerto} en "
                f"{espera_s:g} s; se sigue con el arranque.\n"
            )
    return False


def _puerto_del_relevo(entorno: Any) -> int | None:
    """The port of the run being replaced, from the marker in the environment."""
    if not entorno:
        return None
    marca = str(entorno.get(MARCA, "")).strip()
    if not marca:
        return None
    try:
        return int(marca)
    except ValueError:
        return None


def responde(url: str, timeout: float = 2.0) -> bool:
    """True when the public probe answers, which is what "there is a server"
    means to anything on this machine."""
    try:
        with urlopen(url, timeout=timeout) as respuesta:
            return respuesta.status == 200
    except URLError, OSError, ValueError:
        return False


def info_en(url_base: str) -> dict[str, Any]:
    """What the public probe answers, or {} when it answers nothing.

    The route is public by design —the window polls it to know the server is
    ready— and it carries the title, the version and the run id: never a value a
    user wrote, and never a credential.
    """
    try:
        with urlopen(f"{url_base}{RUTA_DE_INFO}", timeout=2) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8") or "{}")
    except URLError, OSError, ValueError:
        return {}
    return datos if isinstance(datos, dict) else {}


def solicitar_reinicio(
    carpeta: str | Path | None = None,
    espera_s: float = ESPERA_ARRANQUE_S,
) -> Reinicio:
    """Ask the running server to restart itself, and measure that it did.

    `mag server set` comes here once the change is persisted. Four answers, all
    of them the truth:

    - "sin-servidor" —no record, or a record whose port does not answer: nothing
      was restarted, and the change applies to the next start;
    - "registro-ajeno" —the port answers with a run id that is not the one the
      record names: the record is stale and is forgotten, nothing is restarted;
    - "reiniciado" —the port answered, stopped answering, and answered again
      with a DIFFERENT run id, which is the only way to say "this is another
      process";
    - `RelevoError` —the request was refused, or the new run never answered.
    """
    registro = leer(carpeta)
    if registro is None:
        return Reinicio("sin-servidor")
    base = f"http://127.0.0.1:{registro.port}"
    if not responde(f"{base}{RUTA_DE_INFO}"):
        borrar(carpeta)
        return Reinicio("sin-servidor", anterior=registro.arranque)
    vivo = info_en(base).get("arranque")
    if vivo and vivo != registro.arranque:
        borrar(carpeta)
        return Reinicio(
            "registro-ajeno", arranque=str(vivo), anterior=registro.arranque
        )
    pedido = PedidoHTTP(
        f"{base}{RUTA}",
        data=json.dumps({"nonce": registro.nonce}).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(pedido, timeout=60) as respuesta:
            json.loads(respuesta.read().decode("utf-8") or "{}")
    except (URLError, OSError, ValueError) as exc:
        raise RelevoError(f"el servidor no aceptó el reinicio: {exc}") from exc
    plazo = time.monotonic() + espera_s
    while time.monotonic() < plazo:
        actual = info_en(base).get("arranque")
        if actual and actual != registro.arranque:
            return Reinicio(
                "reiniciado", arranque=str(actual), anterior=registro.arranque
            )
        time.sleep(SONDEO_S)
    raise RelevoError(
        f"el servidor no volvió a responder en el puerto {registro.port} "
        f"tras {espera_s:g} s"
    )


# --- The exit, server side --------------------------------------------------

#: The uvicorn server of this process, installed by `_run_server`. The route
#: asks it to exit, which is the graceful shutdown uvicorn already has: the
#: listener closes, the connections finish, the process ends.
_SERVIDOR: list[Any] = []


class Final:
    """The end of this process, by a moment that can only come closer.

    A server that has closed everything can still be a process: the interpreter
    waits for its threads, and one of them may be waiting for a model for as long
    as the model likes. It keeps the lock of the state folder meanwhile, so the
    server that should follow cannot start.
    """

    def __init__(self) -> None:
        self._limite: float | None = None
        self._cambio = threading.Condition()

    def antes_de(self, segundos: float) -> None:
        """End the process in `segundos` at most, unless it ends by itself."""
        limite = time.monotonic() + segundos
        with self._cambio:
            nuevo = self._limite is None
            if self._limite is None or limite < self._limite:
                self._limite = limite
            self._cambio.notify()
        if nuevo:
            threading.Thread(target=self._vigilar, name="final", daemon=True).start()

    def anular(self) -> None:
        with self._cambio:
            self._limite = None
            self._cambio.notify()

    def _vigilar(self) -> None:
        with self._cambio:
            while self._limite is not None:
                resto = self._limite - time.monotonic()
                if resto <= 0:
                    break
                self._cambio.wait(resto)
            else:
                return
        with contextlib.suppress(Exception):
            sys.stderr.write("The server is closed and its process is ended.\n")
            sys.stderr.flush()
        os._exit(0)


#: The end of the process of each server above, in the same order.
_FINALES: list[Final] = []


def instalar_servidor(servidor: Any) -> None:
    """Remember the server this process runs, so a request can stop it."""
    _SERVIDOR.append(servidor)


def servir(servidor: Any, dedicado: bool = False) -> None:
    """Run `servidor`, and do not let the process outlive it for long.

    `dedicado` says that the process exists for this server and nothing follows
    it, like the worker of the per-user service. Otherwise the end is only forced
    while `run` has not returned or when a replacement is waiting.
    """
    final = Final()
    _FINALES.append(final)
    sirve = getattr(servidor, "serve", None)
    if sirve is not None:

        async def serve(sockets: Any = None) -> None:
            try:
                await sirve(sockets)
            finally:
                final.antes_de(REMATE_S)

        servidor.serve = serve
    try:
        servidor.run()
    finally:
        if final in _FINALES:
            _FINALES.remove(final)
            if not dedicado:
                final.anular()


def solicitar_salida(drenaje_s: int = DRENAJE_S) -> None:
    """Ask uvicorn to stop serving: the graceful exit of a running server.

    uvicorn checks `should_exit` between requests, so a request that answers
    first —this one— is answered, and the shutdown starts afterwards. From here
    on the process has a last moment, and `servir` can no longer lift it.
    """
    for servidor in _SERVIDOR:
        with contextlib.suppress(AttributeError, TypeError):
            servidor.config.timeout_graceful_shutdown = drenaje_s
        with contextlib.suppress(AttributeError, TypeError):
            servidor.should_exit = True
    while _FINALES:
        _FINALES.pop().antes_de(SALIDA_S)


def instalar_ruta(app, token: str, aprobacion: str, registro: Registro | None) -> None:
    """Install the restart route, when this run has a record to be restarted by.

    `create_app` calls it in both of its branches —the stub and the full mount—
    because the route belongs to the product's own surface and not to the
    vendored one. It answers 400 without the nonce, 200 with the run id and the
    pid of the replacement, and no credential travels in either direction: the
    frame with the two credentials goes to the child's pipe, not to the body of
    a response.
    """
    if registro is None:
        return

    # `Request` is what makes FastAPI hand the body to this route instead of
    # reading it as a query field, so a call without a body is refused HERE
    # with 400 and not by the framework's own 422.
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @app.post(RUTA)
    async def reiniciar(peticion: Request):
        carga: Any = {}
        with contextlib.suppress(Exception):
            carga = await peticion.json()
        nonce = carga.get("nonce") if isinstance(carga, dict) else None
        if not isinstance(nonce, str) or not secrets.compare_digest(
            nonce, registro.nonce
        ):
            return JSONResponse(
                {"detail": "falta el nonce de este arranque"}, status_code=400
            )
        pid = lanzar_relevo(registro, token, aprobacion)
        solicitar_salida()
        return {"arranque": registro.arranque, "relevo": pid}
