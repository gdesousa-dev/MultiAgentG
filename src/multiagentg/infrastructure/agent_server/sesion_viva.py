"""The live session: what closing the app must not lose (P-118).

Closing the window —or rebooting the machine— ends one process and starts
another. Most of what the user was doing already survives it, because it is on
disk and not in memory: the conversation and everything it holds (its events,
its agent, its confirmation policy and the state it stopped in, which is where
`waiting_for_confirmation` comes back from) lives in the server's data dir, and
the active mode lives in `prefs.toml`. What lived only in that process's memory
and was lost was:

- **which conversation was live.** The next start had no idea where the user
  was, so it dropped them on the home screen to pick a conversation again.
- **the tray of pending confirmations** (P-044): a bash command, an MCP server,
  a command hook, a skill command or a message still waiting for an answer.
  Whoever asked still owed it.

So the session keeps one small record, `sesion.json`, and the server restores
both halves of it on boot: the tray is re-seeded with the ids it had, so the
screen that shows them keeps showing the same ones and the 409 routes that
pointed at them still point at them, and the live conversation is what the
interface opens —`/static/` sends the browser to its route when there is one—
and what `GET /api/sesion` answers.

Where the record lives: in the server's data dir, next to `conversations/`,
`mag.db` and `bash_events/` (the same rule `mag.db` follows: next to the
conversations it belongs to), falling back to the state dir when the server was
not told one. That is the store that already exists —the fix adds one file to
it, not a second store.

What the record does not hold, ever, is the session token. It travels by the
private channel (P-075), is born with each run and is forgotten when it ends;
nothing here may bring it back to disk. The tray entries it does hold are
commands, paths and argument fingerprints, which is exactly what the tray
already showed on screen.
"""

import contextlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

#: The name of the record, in the server's data dir.
NOMBRE_DEL_FICHERO = "sesion.json"
#: The shape of the record. An old one that does not declare a version is read
#: as empty rather than guessed at.
VERSION = 1

# A conversation id is a UUID, written with or without dashes: the vendor uses
# `UUID.hex` for the folder name, and the same conversation can be named either
# way depending on where it is read from. Anything else names no conversation,
# so it is rejected before touching the disk (the same rule the transcript
# route uses).
#: The UUID with dashes (`ConversationInfo.id`) and the flat hex of the folder
#: name the vendor writes (`UUID.hex`). Both name the same conversation.
_UUID_CON_GUIONES = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_UUID_HEX = re.compile(r"^[0-9a-fA-F]{32}$")


def id_de_conversacion_valido(valor: Any) -> bool:
    """True if `valor` can name a conversation of this server."""
    if not isinstance(valor, str):
        return False
    if "-" in valor:
        return _UUID_CON_GUIONES.fullmatch(valor) is not None
    return _UUID_HEX.fullmatch(valor) is not None


def ruta_del_fichero(directorio: Path | None) -> Path:
    """The record's path: the data dir if it is known, the state dir if not."""
    from multiagentg.infrastructure import doctor

    base = Path(directorio) if directorio is not None else doctor.default_state_dir()
    return base / NOMBRE_DEL_FICHERO


@dataclass(frozen=True, slots=True)
class Sesion:
    """What the app was doing when it was closed."""

    conversacion: str = ""
    espacio: str = ""
    actualizada: float = 0.0
    pendientes: tuple[dict, ...] = ()

    def payload(self) -> dict:
        """The session as `GET /api/sesion` answers it."""
        return {
            "conversation": (
                {
                    "id": self.conversacion,
                    "workspace": self.espacio,
                    "updated_at": self.actualizada,
                }
                if self.conversacion
                else None
            ),
            "pending_confirmations": list(self.pendientes),
        }


class SesionViva:
    """The live session: the conversation in use and the tray, on disk (P-118).

    One instance per server. It holds the record in memory, writes it on every
    change that matters and reads it once at boot, so that a closed app leaves
    the next one able to continue exactly where the user was.
    """

    def __init__(self, ruta: Path, conversaciones: Path | None = None) -> None:
        self.ruta = Path(ruta)
        self.conversaciones = (
            Path(conversaciones)
            if conversaciones is not None
            else self.ruta.parent / "conversations"
        )
        self._cerrojo = threading.Lock()
        self._sesion = Sesion()

    # --- Reading and writing the record -------------------------------------

    def barrer_huerfanos(self) -> int:
        """Remove the temporary files of runs that died while writing.

        The record is written atomically, so a process killed in the middle of
        a write leaves the previous record whole; what it does leave behind is
        its own temporary file, named after its pid, which no future run will
        ever adopt. On a machine rebooted mid-write those accumulate in the data
        dir, one per kill, and nothing reads them. They are swept when a run
        opens the session: the file of a live writer carries the pid of the
        process that owns it, so only the ones whose owner is gone are removed.
        A pid nobody can be asked about -- another user's process, where the
        question needs a permission on either platform -- counts as gone,
        because the record is a convenience and not a precondition: the worst
        case is a live writer whose next `os.replace` finds its file already
        renamed, and nothing else stops working.
        """
        barridos = 0
        try:
            candidatos = list(self.ruta.parent.glob(f"{self.ruta.name}.*.tmp"))
        except OSError:
            return 0
        for temporal in candidatos:
            pid = temporal.name[len(self.ruta.name) + 1 : -len(".tmp")]
            if not pid.isdigit():
                continue
            try:
                os.kill(int(pid), 0)
            except OSError, ValueError:
                # No such process: this temporary file belongs to a run that
                # died, and the record it was writing is no longer coming.
                with contextlib.suppress(OSError):
                    temporal.unlink()
                    barridos += 1
        return barridos

    def restaurar(self) -> int:
        """Read what the previous run left; return how many are pending.

        A record that cannot be read is an empty session, never an error: a
        corrupt file must not stop the server from starting. The conversation it
        names is checked against the disk, and a pointer to a conversation that
        no longer exists (deleted, or another data dir) is dropped here instead
        of sending the interface to a 404.
        """
        with self._cerrojo:
            datos = self._leer_del_disco()
            self._sesion = Sesion(
                conversacion=str(datos.get("conversation_id", "")),
                espacio=str(datos.get("workspace", "")),
                actualizada=float(datos.get("updated_at", 0.0) or 0.0),
                pendientes=tuple(datos.get("confirmations", ()) or ()),
            )
            restauradas = len(self._sesion.pendientes)
            if self._sesion.conversacion and not self._existe_la_conversacion(
                self._sesion.conversacion
            ):
                # A stale pointer is not a session: it is rewritten as empty so
                # the record stops claiming a conversation that is gone.
                self._sesion = replace(self._sesion, conversacion="", espacio="")
                self._escribir()
            return restauradas

    def _leer_del_disco(self) -> dict:
        try:
            texto = self.ruta.read_text(encoding="utf-8-sig")
        except OSError:
            return {}
        try:
            datos = json.loads(texto)
        except ValueError:
            return {}
        if not isinstance(datos, dict) or datos.get("version") != VERSION:
            return {}
        return datos

    def _escribir(self) -> None:
        """Write the record atomically: a half-written file is no session."""
        temporal = self.ruta.with_name(f"{self.ruta.name}.{os.getpid()}.tmp")
        carga = {
            "version": VERSION,
            "conversation_id": self._sesion.conversacion,
            "workspace": self._sesion.espacio,
            "updated_at": self._sesion.actualizada,
            "confirmations": list(self._sesion.pendientes),
        }
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            temporal.write_text(
                json.dumps(carga, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(temporal, self.ruta)
        except OSError:
            # The session is a convenience, not a precondition: if it cannot be
            # written, the server runs and the next start simply does not resume.
            with contextlib.suppress(OSError):
                temporal.unlink()

    def _existe_la_conversacion(self, conversacion: str) -> bool:
        if not conversacion:
            return True
        if not id_de_conversacion_valido(conversacion):
            return False
        return (self.conversaciones / conversacion.replace("-", "")).is_dir()

    # --- The live conversation ----------------------------------------------

    def marcar_conversacion(self, conversacion: object, espacio: str = "") -> None:
        """`conversacion` is the one the user is in from now on.

        Se guarda sin guiones, que es como el vendor nombra la carpeta de la
        conversación en disco y como la interfaz la abre (`/conversations/<id>`):
        una sola forma de nombrarla en el registro. Lo que no sea un id de
        conversación se ignora: el registro no guarda nada que no comprobar.
        """
        if not isinstance(conversacion, str) or not id_de_conversacion_valido(
            conversacion
        ):
            # Lo que no sea un id de conversación no se guarda.
            return
        conversacion = conversacion.replace("-", "")
        with self._cerrojo:
            self._sesion = replace(
                self._sesion,
                conversacion=conversacion,
                espacio=espacio or self._sesion.espacio,
                actualizada=time.time(),
            )
            self._escribir()

    def olvidar_conversacion(self) -> None:
        """Forget the live one (its conversation was deleted)."""
        with self._cerrojo:
            if not self._sesion.conversacion:
                return
            self._sesion = replace(self._sesion, conversacion="", espacio="")
            self._escribir()

    def conversacion(self) -> str:
        with self._cerrojo:
            return self._sesion.conversacion

    # --- The tray ------------------------------------------------------------

    def pendientes(self) -> tuple[dict, ...]:
        with self._cerrojo:
            return self._sesion.pendientes

    def fijar_pendientes(self, pendientes) -> None:
        """Mirror the tray into the record. The tray stays the source of truth."""
        limpios = tuple(p for p in pendientes if isinstance(p, dict))
        with self._cerrojo:
            if limpios == self._sesion.pendientes:
                return
            self._sesion = replace(self._sesion, pendientes=limpios)
            self._escribir()

    def payload(self) -> dict:
        with self._cerrojo:
            return self._sesion.payload()


def abrir(conversations_path: Path | None) -> SesionViva:
    """The session of this server, with the previous run already restored."""
    ruta = ruta_del_fichero(
        Path(conversations_path).parent if conversations_path is not None else None
    )
    conversaciones = (
        Path(conversations_path)
        if conversations_path is not None
        else ruta.parent / "conversations"
    )
    sesion = SesionViva(ruta, conversaciones)
    sesion.barrer_huerfanos()
    sesion.restaurar()
    return sesion


def registrar_rutas(app, token: str, sesion: SesionViva) -> None:
    """`GET /api/sesion`: where the interface continues, after a restart.

    It is a route of our own, with our credentials (Bearer and loopback), and it
    answers the same thing the record holds: the conversation that was live and
    what was still waiting in the tray. The shell of the desktop app can ask it
    before opening the interface; the interface itself learns it from the
    redirect of `/static/`, which does not need to ask anyone.
    """
    from fastapi import Request

    from multiagentg.infrastructure.agent_server.agent_server import (
        _check_bearer_or_401,
    )

    @app.get("/api/sesion")
    async def sesion_get(request: Request):
        _check_bearer_or_401(request, token)
        return sesion.payload()
