"""Undo and redo of what the gate let the agent write (P-114).

The agent edits a file, the turn ends and the only way back was a manual
`git stash`: an edit the agent made could not be undone step by step. Here
every write that passes the gate —the editor and `apply_patch`, the two tools
that change files, which is the same list the gate decides with
(`gate_ejecucion.rutas_editadas`)— leaves a step behind, and the state BEFORE
the write is kept so that undoing returns the file and redoing reapplies it.

What is reused, and what is deliberately NOT built:

- the snapshots live in the git stash this repo already has, with the same
  `mag-undo:` prefix and in the same pile (`ops_historial.captura`,
  `ops_historial.restaurar`): one history, one reversal mechanism. The manual
  `mag deshacer` (`ops_historial.instantanea`/`deshacer`/`lista`) keeps working
  over the same pile, so an operator sees the steps there too.
- the record of steps is the gate's own record: the conversation state, the
  same place where the gate writes its decisions (`state.block_action`,
  `state.execution_status`, see `pasar_por_la_puerta`). A step lives in
  `state.agent_state["mag_undo"]`, persisted with the conversation, so the
  conversation reflects every undo and redo.
- a write the gate denied never reaches the execution seam (the vendor
  partitions blocked actions out before executing, `_ActionBatch.prepare`), so
  a denied write leaves no step to undo. The seam itself is the one
  `formato_tras_escritura` (P-116) already uses, `Agent._execute_action_event`,
  so there is no second hook point.

Rules the machinery keeps:

- the gate commands: only what the gate authorized is captured.
- no ghost states: the pointer never sits at a step that does not exist, and a
  step left half-written (a crashed turn) is dropped, not kept as a phantom.
- no silent destruction: undoing never loses what was in the tree without
  saying it —the state that was there is captured first and its stash entry is
  named in the answer— and the limit of the history (`MAX_PASOS`) is stated in
  every answer, with each discarded step kept visible as `descartado` instead
  of vanishing.
"""

import asyncio
import functools
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from multiagentg.infrastructure import ops_historial
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    _directorio_de_trabajo,
    autenticar_peticion,
    rutas_editadas,
)

logger = logging.getLogger(__name__)

#: Key under `agent_state` where one conversation keeps its record.
CLAVE = "mag_undo"
#: How many steps one conversation remembers. The limit is SAID: it travels in
#: every answer and a step dropped by it is kept visible as `descartado`.
MAX_PASOS = 25
#: How many discarded steps stay visible in the record.
MAX_DESCARTADOS = 10

#: A step whose write is in the tree and can be undone.
HECHO = "hecho"
#: A step whose write was undone: redoing reapplies it.
DESHECHO = "deshecho"
#: A step whose write has not finished: not a point of the history yet.
EN_CURSO = "en curso"
#: A step the history let go, with its reason: said, never silent.
DESCARTADO = "descartado"

_MARCA = "_mag_historial_del_agente"


class SinNadaQueDeshacer(ValueError):
    """There is no step to undo: the boundary, said instead of invented."""


class SinNadaQueRehacer(ValueError):
    """There is no step to redo: the boundary, said instead of invented."""


# --- The record of one conversation -----------------------------------------


def _paso_valido(paso, incluir_en_curso: bool) -> bool:
    """True if this dict has the shape of a step of this history."""
    if not isinstance(paso, dict):
        return False
    if not isinstance(paso.get("id"), str) or not paso["id"]:
        return False
    estados = (HECHO, DESHECHO, EN_CURSO) if incluir_en_curso else (HECHO, DESHECHO)
    if paso.get("estado") not in estados:
        # A step left `EN_CURSO` never finished: its write has no closing
        # snapshot, so it is not a point of the history (no ghost states).
        return False
    return isinstance(paso.get("pre"), str) and isinstance(paso.get("post"), str)


class HistorialDePasos:
    """The undo/redo record of one conversation: steps, pointer, discards.

    The pointer (`punto`) is the number of steps currently applied: the steps
    before it are in the tree, the ones at or after it are undone (redoable).
    It only moves when a step is really undone or redone, so it can never sit
    at a point that does not exist.
    """

    def __init__(self, pasos=None, punto: int = 0, descartados=None) -> None:
        self.pasos: list[dict] = list(pasos or [])
        self.punto = int(punto)
        self.descartados: list[dict] = list(descartados or [])

    @classmethod
    def de_registro(
        cls, registro, incluir_en_curso: bool = False
    ) -> "HistorialDePasos":
        """The history a record describes, read back without guessing at it.

        A step left `EN_CURSO` —a turn that ended before closing it— is a
        ghost: it is dropped, because its write has no closing snapshot. Only
        the step that is being closed right now loads with them, which is how
        it is found to be closed.
        """
        if not isinstance(registro, dict):
            return cls()
        pasos = [
            p for p in registro.get("pasos", []) if _paso_valido(p, incluir_en_curso)
        ]
        punto = registro.get("punto", len(pasos))
        if not isinstance(punto, int) or isinstance(punto, bool):
            punto = len(pasos)
        punto = max(0, min(punto, len(pasos)))
        descartados = [
            d
            for d in registro.get("descartados", [])
            if isinstance(d, dict) and isinstance(d.get("id"), str)
        ]
        return cls(pasos, punto, descartados)

    def como_registro(self) -> dict:
        """The history as a record: plain dicts, JSON-shaped, for `agent_state`."""
        return {
            "pasos": [dict(paso) for paso in self.pasos],
            "punto": self.punto,
            "descartados": [dict(paso) for paso in self.descartados],
        }

    def payload(self) -> dict:
        """What the history answers to whoever asks, with its limit said."""
        return {
            "pasos": [dict(paso) for paso in self.pasos],
            "punto": self.punto,
            "descartados": [dict(paso) for paso in self.descartados],
            "limite": MAX_PASOS,
        }

    def abrir(self, paso: dict) -> None:
        """Record a step that is starting: its `pre` snapshot is already taken.

        What was undone above the pointer stops being reachable —a new write
        invalidates redoing it—, so those steps leave the list and stay visible
        in `descartados` with their reason: said, never silent.
        """
        for viejo in self.pasos[self.punto :]:
            self._descartar(viejo, "a new write invalidated what was undone")
        del self.pasos[self.punto :]
        self.pasos.append(paso)
        self.punto = len(self.pasos)
        self._podar()

    def cerrar(self, paso_id: str, post: str) -> None:
        """Close a step with the snapshot taken after its write.

        A step whose write changed nothing is removed: the tree was clean
        before and is clean after (`pre` and `post` both empty), or the
        snapshot after is the same one as before. There is nothing to undo
        and keeping it would be a ghost.
        """
        for indice, paso in enumerate(self.pasos):
            if paso.get("id") != paso_id or paso.get("estado") != EN_CURSO:
                continue
            if not post or post == paso.get("pre"):
                self.pasos.pop(indice)
                self.punto = len(self.pasos)
                return
            paso["post"] = post
            paso["estado"] = HECHO
            return

    def paso_para_deshacer(self) -> dict:
        """The step an undo would return, or the boundary said."""
        if self.punto <= 0:
            raise SinNadaQueDeshacer("there is nothing to undo")
        paso = self.pasos[self.punto - 1]
        if paso.get("estado") != HECHO:
            raise SinNadaQueDeshacer(
                f"the oldest step was discarded by the limit of {MAX_PASOS} steps"
            )
        return paso

    def paso_para_rehacer(self) -> dict:
        """The step a redo would reapply, or the boundary said."""
        if self.punto >= len(self.pasos):
            raise SinNadaQueRehacer("there is nothing to redo")
        paso = self.pasos[self.punto]
        if paso.get("estado") != DESHECHO:
            raise SinNadaQueRehacer("the next step is not one that was undone")
        return paso

    def marcar_deshecho(self, paso_id: str) -> None:
        """Move the pointer back over this step, after its files were returned."""
        if 0 < self.punto <= len(self.pasos):
            paso = self.pasos[self.punto - 1]
            if paso.get("id") == paso_id and paso.get("estado") == HECHO:
                paso["estado"] = DESHECHO
                self.punto -= 1

    def marcar_hecho(self, paso_id: str) -> None:
        """Move the pointer forward over this step, after its files were reapplied."""
        if 0 <= self.punto < len(self.pasos):
            paso = self.pasos[self.punto]
            if paso.get("id") == paso_id and paso.get("estado") == DESHECHO:
                paso["estado"] = HECHO
                self.punto += 1

    def _descartar(self, paso: dict, motivo: str) -> None:
        """Keep a step the history let go, visible, with its reason."""
        self.descartados.append({**paso, "estado": DESCARTADO, "motivo": motivo})
        while len(self.descartados) > MAX_DESCARTADOS:
            self.descartados.pop(0)

    def _podar(self) -> None:
        """Apply the limit: the oldest step goes, said, never silently."""
        if len(self.pasos) <= MAX_PASOS:
            return
        self._descartar(self.pasos[0], f"the history keeps the last {MAX_PASOS} steps")
        self.pasos.pop(0)
        self.punto = max(0, self.punto - 1)


@dataclass(frozen=True, slots=True)
class Resultado:
    """What an undo or a redo did, and what it says happened."""

    sentido: str
    paso: dict
    resguardo: str
    registro: dict

    def respuesta(self) -> dict:
        aviso = (
            f"the state that was there is kept in the stash: {self.resguardo}"
            if self.resguardo
            else "the tree was clean: there was nothing to set aside"
        )
        return {
            "sentido": self.sentido,
            "paso": self.paso,
            "resguardo": self.resguardo,
            "aviso": aviso,
            "punto": self.registro.get("punto", 0),
            "limite": MAX_PASOS,
        }


# --- Locks -------------------------------------------------------------------

#: One lock per conversation (keyed by its conversation id) and one per repo
#: (keyed by its path). The conversation lock is the outer one everywhere —the
#: hook holds it across the whole write, a route across its whole operation— so
#: two threads never read-modify-write the same record, and the repo lock, taken
#: only while inside the conversation one, serializes the git snapshots. Nothing
#: takes the conversation lock while holding the repo one, so the order never
#: inverts.
_CERROJOS: dict[str, threading.RLock] = {}
_CERROJO_DE_CERROJOS = threading.Lock()


def _cerrojo(clave: str) -> threading.RLock:
    """Un cerrojo reentrante: el mismo hilo puede volver a tomarlo.

    El envoltorio del agente mantiene el de la conversación sobre toda la
    escritura y, dentro, abre y cierra el paso, que lo toman otra vez; entre
    hilos sigue excluyendo, que es lo que se busca.
    """
    with _CERROJO_DE_CERROJOS:
        existente = _CERROJOS.get(clave)
        if existente is None:
            existente = threading.RLock()
            _CERROJOS[clave] = existente
        return existente


def _cerrojo_de_conversacion(estado) -> threading.RLock:
    return _cerrojo("conversacion:" + str(getattr(estado, "id", "") or ""))


def _cerrojo_de_repo(repo: str) -> threading.RLock:
    return _cerrojo("repo:" + str(repo))


# --- Reading and writing the record in the conversation state ----------------


def _registro_de(estado) -> dict:
    """The record this conversation carries, read under its own state lock."""
    with estado as bloque:
        actual = bloque.agent_state if isinstance(bloque.agent_state, dict) else {}
        registro = actual.get(CLAVE)
    return registro if isinstance(registro, dict) else {}


def _fijar_registro(estado, registro: dict) -> None:
    """Write the record back, under the state lock: the write persists on exit.

    `agent_state` is reassigned, never mutated in place, which is how the
    vendored state asks for its autosave to notice. A conversation with
    nothing to say —no steps, nothing discarded— carries no record at all:
    an empty history is not a state to keep.
    """
    with estado as bloque:
        actual = bloque.agent_state if isinstance(bloque.agent_state, dict) else {}
        if not registro.get("pasos") and not registro.get("descartados"):
            if CLAVE in actual:
                bloque.agent_state = {k: v for k, v in actual.items() if k != CLAVE}
            return
        bloque.agent_state = {**actual, CLAVE: registro}


# --- The seam: before and after a gated write --------------------------------


def _rutas_seguras(action_event) -> tuple[str, ...]:
    """What this action writes, or nothing if the action cannot be read."""
    try:
        return rutas_editadas(action_event)
    except Exception:
        return ()


def _etiqueta(action_event, rutas: tuple[str, ...]) -> str:
    """What the step is called: the tool and the first file it touches."""
    herramienta = str(getattr(action_event, "tool_name", "") or "tool")
    if not rutas:
        return herramienta
    primero = Path(rutas[0]).name
    if len(rutas) > 1:
        return f"{herramienta} {primero} +{len(rutas) - 1} more"
    return f"{herramienta} {primero}"


def _repo_del_estado(estado) -> str:
    """The git repo of this conversation's workspace, or empty if there is none."""
    repo = _directorio_de_trabajo(estado)
    if not repo or not Path(repo, ".git").exists():
        return ""
    return str(repo)


def _abrir_paso(estado, action_event, rutas: tuple[str, ...], pre: str) -> dict:
    """Open the step: its `pre` snapshot in, pointer moved over it."""
    paso = {
        "id": uuid.uuid4().hex[:12],
        "etiqueta": _etiqueta(action_event, rutas),
        "rutas": list(rutas),
        "pre": pre,
        "post": "",
        "estado": EN_CURSO,
        "ts": time.time(),
    }
    with _cerrojo_de_conversacion(estado):
        historial = HistorialDePasos.de_registro(_registro_de(estado))
        historial.abrir(paso)
        _fijar_registro(estado, historial.como_registro())
    return paso


def _cerrar_paso(estado, paso_id: str, post: str) -> None:
    """Close the step with its `post` snapshot, or remove it if nothing changed.

    It loads with the step in progress included: that is the one being closed.
    """
    with _cerrojo_de_conversacion(estado):
        historial = HistorialDePasos.de_registro(_registro_de(estado), True)
        historial.cerrar(paso_id, post)
        _fijar_registro(estado, historial.como_registro())


def _ejecutar_con_historial(original, self, conversation, action_event):
    """Run the tool with the tree photographed around it (P-114).

    The conversation lock is held across the whole thing —snapshot before,
    the write itself, snapshot after— so two writes of the same conversation
    cannot interleave and blur which step owns which change. Nothing here may
    break the agent's loop: a git that fails is logged and the write simply
    runs without a step, the same way formatting runs best-effort (P-116).
    """
    estado = getattr(conversation, "state", None)
    repo = _repo_del_estado(estado) if estado is not None else ""
    if not repo:
        return original(self, conversation, action_event)
    rutas = _rutas_seguras(action_event)
    if not rutas:
        return original(self, conversation, action_event)
    try:
        with _cerrojo_de_conversacion(estado):
            try:
                with _cerrojo_de_repo(repo):
                    pre = ops_historial.captura(
                        repo, f"step {_etiqueta(action_event, rutas)} before"
                    )
            except Exception:
                logger.exception("the snapshot before the write failed")
                return original(self, conversation, action_event)
            paso = _abrir_paso(estado, action_event, rutas, pre)
            try:
                eventos = original(self, conversation, action_event)
            finally:
                try:
                    with _cerrojo_de_repo(repo):
                        post = ops_historial.captura(repo, f"step {paso['id']} after")
                    _cerrar_paso(estado, paso["id"], post)
                except Exception:
                    logger.exception("the snapshot after the write failed")
            return eventos
    except Exception:
        # The write itself did not happen: nothing was captured that needs
        # closing, so the tool runs once, plainly.
        logger.exception("the undo history could not follow this write")
        return original(self, conversation, action_event)


def _envolver_ejecucion(clase) -> None:
    """`_execute_action_event` photographs the tree around each write (idempotent)."""
    original = clase._execute_action_event
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _execute_action_event(self, conversation, action_event):
        if conversation is None or not _rutas_seguras(action_event):
            return original(self, conversation, action_event)
        estado = getattr(conversation, "state", None)
        bloqueadas = getattr(estado, "blocked_actions", None) or {}
        if getattr(action_event, "id", "") in bloqueadas:
            # Denied by the gate: the write leaves no step to undo (P-114).
            return original(self, conversation, action_event)
        return _ejecutar_con_historial(original, self, conversation, action_event)

    setattr(_execute_action_event, _MARCA, True)
    clase._execute_action_event = _execute_action_event


# --- Undo and redo -----------------------------------------------------------


def _operar(estado, repo: str, sentido: str) -> Resultado:
    """Undo or redo one step of this conversation, record and tree together.

    The whole thing runs under the conversation lock —read the record, move the
    tree, write the record— so no agent write can slip in between. Before the
    tree is touched, whatever is in it right now is captured: undoing never
    loses what was there without saying where it went.
    """
    with _cerrojo_de_conversacion(estado):
        historial = HistorialDePasos.de_registro(_registro_de(estado))
        if sentido == "deshacer":
            paso = historial.paso_para_deshacer()
        else:
            paso = historial.paso_para_rehacer()
        with _cerrojo_de_repo(repo):
            resguardo = ops_historial.captura(repo, f"resguardo {paso['id']}")
            destino = paso["pre"] if sentido == "deshacer" else paso["post"]
            ops_historial.restaurar(repo, destino)
        if sentido == "deshacer":
            historial.marcar_deshecho(paso["id"])
        else:
            historial.marcar_hecho(paso["id"])
        registro = historial.como_registro()
        _fijar_registro(estado, registro)
    return Resultado(sentido, paso, resguardo, registro)


# --- Routes ------------------------------------------------------------------


def _credencial_de_aprobacion(request) -> str | None:
    """The approval credential of this server, read from the state per request."""
    return getattr(request.app.state, "approval_token", None)


async def _estado_de_la_conversacion(request, conversacion: str):
    """The live state of this conversation, through the vendored service.

    The service is reached the way the rest of the app does
    (`request.app.state.conversation_service`) and the conversation through its
    own loader, so a conversation the server has not hydrated yet is read from
    disk instead of invented.
    """
    from uuid import UUID

    from fastapi import HTTPException

    from multiagentg.infrastructure.agent_server.sesion_viva import (
        id_de_conversacion_valido,
    )

    if not id_de_conversacion_valido(conversacion):
        raise HTTPException(status_code=400, detail="not a conversation id")
    servicio = getattr(request.app.state, "conversation_service", None)
    if servicio is None:
        raise HTTPException(
            status_code=503, detail="this app has no conversation service"
        )
    try:
        eventos = await servicio.get_event_service(UUID(conversacion))
    except Exception as exc:
        # The runtime refuses (a lease held by another instance, a credential
        # binding to activate): there is no live state to undo over.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if eventos is None:
        raise HTTPException(status_code=404, detail="unknown conversation")
    viva = eventos.get_conversation()
    if viva is None:
        raise HTTPException(status_code=404, detail="the conversation has no runtime")
    return viva.state


async def _operar_en_la_ruta(request, conversacion: str, sentido: str) -> dict:
    """The answer of one undo or redo, with its boundaries said."""
    from fastapi import HTTPException

    estado = await _estado_de_la_conversacion(request, conversacion)
    repo = _repo_del_estado(estado)
    if not repo:
        raise HTTPException(
            status_code=400,
            detail="the conversation has no git workspace to undo over",
        )
    try:
        resultado = await asyncio.to_thread(_operar, estado, repo, sentido)
    except (SinNadaQueDeshacer, SinNadaQueRehacer) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ops_historial.OpsError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return resultado.respuesta()


def _conversacion_de_la_peticion(request, datos: dict) -> str:
    """Which conversation the request talks about: the body, or the query."""
    if isinstance(datos, dict):
        conversacion = datos.get("conversation", "")
        if isinstance(conversacion, str) and conversacion:
            return conversacion
    return request.query_params.get("conversation") or ""


def registrar_rutas(app, token: str) -> None:
    """The three routes of the history: list, undo, redo (P-114).

    They hang from our own credentials (Bearer or session key, plus loopback),
    the same ones the rest of our routes use, and from the conversation each
    request names —or the live one when it names none. They answer 409, not a
    ghost, at the boundaries: nothing to undo and nothing to redo are said.
    """
    from fastapi import Request

    @app.get("/api/deshacer/pasos")
    async def pasos_de_la_conversacion(request: Request):
        autenticar_peticion(request, token, _credencial_de_aprobacion(request))
        conversacion = request.query_params.get("conversation") or ""
        estado = await _estado_de_la_conversacion(request, conversacion)
        return HistorialDePasos.de_registro(_registro_de(estado)).payload()

    @app.post("/api/deshacer/deshacer")
    async def deshacer_un_paso(request: Request, body: dict):
        autenticar_peticion(request, token, _credencial_de_aprobacion(request))
        datos = body if isinstance(body, dict) else {}
        return await _operar_en_la_ruta(
            request, _conversacion_de_la_peticion(request, datos), "deshacer"
        )

    @app.post("/api/deshacer/rehacer")
    async def rehacer_un_paso(request: Request, body: dict):
        autenticar_peticion(request, token, _credencial_de_aprobacion(request))
        datos = body if isinstance(body, dict) else {}
        return await _operar_en_la_ruta(
            request, _conversacion_de_la_peticion(request, datos), "rehacer"
        )


def instalar_historial_agente(app, token: str) -> None:
    """Hook the capture and open the undo/redo routes (P-114).

    Called once from `instalar_gate_ejecucion`, with the vendor already
    importable, next to the formatting install of P-116: this hook wraps the
    vendor's `Agent` last, so the snapshot before the write is taken before
    anything else runs and the one after, once the formatting has run too. The
    routes do not need the vendor, so they are opened by `registrar_rutas`.
    """
    from openhands.sdk.agent import Agent

    _envolver_ejecucion(Agent)
    registrar_rutas(app, token)
