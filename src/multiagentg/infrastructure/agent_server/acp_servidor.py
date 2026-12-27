"""`mag acp`: the product SERVES ACP over stdio, and an editor drives a session (B-39).

The other direction of `acp_permitidos` (P-040): there the product is the ACP
*client* that launches an editor's bridge, and the command it launches is
measured against a closed list before the subprocess exists. Here the product
is the ACP *agent*: an editor —any client of the Agent Client Protocol—
spawns `mag acp`, speaks JSON-RPC over the process's stdio and drives a
conversation of the product.

Three decisions, all taken from what the product already does:

- **The session IS the product's conversation.** `session/new` is
  `POST /api/conversations` of the very app `mag server` mounts
  (`agent_server.create_app`), and the ACP session id IS the conversation id:
  the canvas, the TUI and `/v1` see the same conversation. There is no second
  loop, no second transcript and no second agent: the loop is the vendored
  one, and the gate it already runs under (`gate_ejecucion`, installed by
  `create_app` itself) decides every action of that conversation. What the ACP
  layer adds is the surface an editor controls, and that one goes through the
  SAME gate: the stdio MCP servers a session declares are authorized by
  `gate_superficies.autorizar_servidores_mcp` before the conversation is even
  created, so a deny rule denies the session with its reason instead of
  launching the command.
- **The ask stays in the ONE tray.** When the gate would ask, the conversation
  parks in `waiting_for_confirmation` and the entry is in the single tray of
  `gate_ejecucion.Confirmaciones` (`GET /api/confirmaciones`), the same one the
  canvas and the TUI resolve. The editor is told which confirmation is open —
  the parked turn comes back `refusal` and its `_meta` names the conversation
  and whether it timed out— and the ACP layer does not invent a second approval
  channel, because a second channel would be a bypass.
- **A credential never travels over stdio.** The brain comes from
  `brains.toml` of the state directory and its key from the environment
  (`headless._llm_de_la_corrida`, the same translation the headless run uses);
  an ACP request carries no key at all. A variable an editor declares for its
  MCP server is a NAME: the value is answered from the product's own
  environment, so a credential typed into the editor's request is dropped
  instead of forwarded.

An editor is a person in front of the session, so —unlike the headless run
(P-111)— the workspace is never registered as an unsupervised run space: what
the gate would ask about parks in the tray instead of being denied for having
nobody to answer. The permission mode is the stored one; `--permission` fixes
it for the session and `--agent` runs the session with a declared agent
(P-125), exactly as `mag run` does.

Layer: infrastructure. It talks to `acp` (the Agent Client Protocol package the
vendored bridge is driven with) and to the app the product mounts;
`presentation/cli.py` only opens the door.

Two worlds, two loops, one seam. The ACP protocol is served on this process's
asyncio loop (`acp.run_agent`); the app the product mounts is driven with
starlette's TestClient, which is a blocking portal with its own. They cannot
share a thread: the vendored conversation service writes to subprocesses and to
disks expecting to be driven the way `mag run` and the canvas drive it, from a
thread whose loop is the app's own. So the app's client is OWNED by one plain
thread for the whole life of the process —`_HiloDeLaApp`, started before any
loop of this process runs— and every call of the app is handed to that thread
and awaited from the protocol's loop, which stays free for the editor's
requests and the stream's updates. There is no second app and no second
conversation store: one owner, one loop per side.
"""

import asyncio
import contextlib
import os
import secrets
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from acp import PROTOCOL_VERSION, Agent
from acp.exceptions import RequestError
from acp.helpers import (
    start_tool_call,
    text_block,
    tool_content,
    update_agent_message,
)
from acp.schema import (
    AgentCapabilities,
    AudioContentBlock,
    EmbeddedResourceContentBlock,
    HttpMcpServer,
    ImageContentBlock,
    Implementation,
    InitializeResponse,
    ListSessionsResponse,
    LoadSessionResponse,
    McpServerStdio,
    NewSessionResponse,
    PromptCapabilities,
    PromptResponse,
    ResourceContentBlock,
    SessionInfo,
    SessionMode,
    SessionModeState,
    SseMcpServer,
    TextContentBlock,
    ToolCallProgress,
)

from multiagentg import __version__
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.agent_server import headless, tool_set_mount

#: Seconds between two reads of the conversation while a turn runs: the same
#: cadence the headless run uses (`headless.POLL_S`), so nothing new is tuned.
POLL_S = headless.POLL_S

#: Default ceiling of one driven turn. The product's own, not a new one.
TIMEOUT_S = 600.0

#: `execution_status` values that do not move on their own: the turn is over.
FINAL_STATUSES = frozenset(
    {"finished", "error", "stuck", "idle", "waiting_for_confirmation"}
)

#: What the editor is told when a turn parks in the confirmation tray.
MOTIVO_BANDEJA = "la puerta pide confirmación: queda en la bandeja del producto"

#: The ACP tool call id used for the tray's notice, which is not a tool call.
ID_BANDEJA = "bandeja"


class ACPNoListo(RuntimeError):
    """The ACP server cannot start: no brain, no vendor, no workspace."""


@dataclass(slots=True)
class Montaje:
    """What one `mag acp` process serves, resolved before the first message."""

    #: State directory: `brains.toml`, `permisos.toml`, `prefs.toml`.
    estado: Path
    #: The agent's LLM, taken from the brain (`headless._llm_de_la_corrida`).
    llm: dict
    #: The tool set of the sessions this server creates.
    herramientas: tuple[str, ...]
    #: Permission mode fixed for the session, or empty for the stored one.
    permiso: str = ""
    #: The declared agent of the sessions (P-125), or empty.
    agente: str = ""
    #: Ceiling of one driven turn.
    timeout_s: float = TIMEOUT_S


@dataclass(slots=True)
class Sesion:
    """One ACP session: the conversation of the product it drives."""

    #: The conversation id, which IS the ACP session id.
    conversacion: str
    #: The working directory the editor asked for.
    cwd: str
    #: Events of the conversation already streamed to the editor.
    leidos: int = 0
    #: True once the tray was already reported for this session.
    bandeja_avisada: bool = False


class _HiloDeLaApp:
    """The ONE thread that owns the app's client for the whole process.

    Starlette's TestClient is a blocking portal over the app: the app's
    lifespan, its background tasks and its event bus expect to be driven from
    one thread, the way `mag run` drives them. Two things follow, and both are
    measured:

    - the client is ENTERED from this thread and never leaves it, so the app's
      own loop is always the one that runs;
    - the thread is started BEFORE any event loop of this process runs —in
      `montar`, before `servir`— because a thread that only starts once the
      protocol's loop is alive leaves the app's tasks waiting on it, and a
      request never comes back.

    Every call the ACP layer asks of the app is handed to this thread and
    awaited from the protocol's loop, which stays free for the editor's
    requests and the stream's updates.
    """

    def __init__(self, fabrica_de_app, fabrica_de_cliente) -> None:
        self._fabrica_de_app = fabrica_de_app
        self._fabrica_de_cliente = fabrica_de_cliente
        self.cliente = None
        self._entrado = threading.Event()
        self._cerrar = threading.Event()
        self._hilo = threading.Thread(target=self._vivir, daemon=True)
        self._hilo.start()
        if not self._entrado.wait(timeout=300):
            raise RuntimeError("la app no llegó a montarse en 300 s")

    def _vivir(self) -> None:
        cliente = self._fabrica_de_cliente(
            self._fabrica_de_app(),
            base_url="http://127.0.0.1",
            client=("127.0.0.1", 50000),
            raise_server_exceptions=False,
        )
        with cliente:
            self.cliente = cliente
            self._entrado.set()
            self._cerrar.wait(timeout=3600)

    def llamar(self, funcion, *argumentos, **nombrados):
        """Run one call ON the thread that owns the client.

        `funcion` is already a bound method of the client (`cliente.post`,
        `cliente.get`), so the client is NOT passed again: what travels is the
        call and its arguments, and what answers is this thread.
        """
        return funcion(*argumentos, **nombrados)

    def cerrar(self) -> None:
        if self.cliente is None:
            return
        self._cerrar.set()
        self._hilo.join(timeout=120)


class ServidorACP(Agent):
    """The ACP agent side: an editor drives one conversation of the product."""

    def __init__(self, montaje: Montaje) -> None:
        self._montaje = montaje
        self._conexion = None
        self._app_thread: _HiloDeLaApp | None = None
        self._token = ""
        self._sesiones: dict[str, Sesion] = {}
        self._canceladas: set[str] = set()
        # One driven turn at a time per session: the conversation is a FIFO of
        # its own, and two turns over the same one would interleave.
        self._cerrojos: dict[str, asyncio.Lock] = {}

    # --- the app, ONE per process -------------------------------------------

    def abrir_app(self):
        """Mount the app the product already mounts, before any loop runs.

        Reused rather than rebuilt: `agent_server.create_app` is what `mag
        server` and `mag run` mount, and it installs the execution gate, the
        confirmation tray and the vendored conversation service itself.

        The client belongs to ONE plain thread that owns it for the whole life
        of this process, and that thread starts HERE —with no event loop of
        this process alive— because the vendored service expects to be driven
        the way `mag run` and the canvas drive it, from a thread whose own loop
        is the app's. Starting it later, from a handler, leaves the app's
        background tasks waiting on the protocol's loop and a request never
        comes back. This is the seam between the two worlds: the ACP loop
        answers the editor, the app's own loop answers the product.
        """
        if self._app_thread is not None:
            return self._app_thread.cliente
        from fastapi.testclient import TestClient

        from multiagentg.infrastructure.agent_server import agent_server

        estado = self._montaje.estado
        # The credential of this app is coined here and never leaves the
        # process: it is not any editor's token, and it is not written to
        # disk. stdio carries no credential of any kind.
        self._token = secrets.token_urlsafe(32)
        self._app_thread = _HiloDeLaApp(
            lambda: agent_server.create_app(
                auth_token=self._token,
                conversations_path=estado / "conversations",
                workspace_path=estado / "workspace",
            ),
            TestClient,
        )
        return self._app_thread.cliente

    async def _abrir(self):
        """The app's client, already mounted by `abrir_app`."""
        if self._app_thread is None:
            self.abrir_app()
        hilo = self._app_thread
        if hilo is None:
            raise RuntimeError("la app no llegó a montarse")
        return hilo.cliente

    def _sesion(self) -> dict[str, str]:
        """The session key this process's app was mounted with."""
        return {"X-Session-API-Key": self._token}

    def _autorizacion(self) -> dict[str, str]:
        """The general credential, for the routes that admit it too (P-075)."""
        return {"Authorization": "Bearer " + self._token}

    async def _fuera_del_bucle(self, funcion, *argumentos, **nombrados):
        """Ask the app's own thread for one call of its client.

        The app is driven with starlette's TestClient, which blocks: asked
        from the protocol's own loop it would stop answering the editor for as
        long as the vendored service takes —mounting the app, creating a
        conversation, driving a turn. The client is not thread-safe either, so
        the call is handed to the thread that owns it and awaited here: the
        protocol's loop stays free for the editor's requests and the stream's
        updates, and the app keeps being driven the way it always was.
        """
        cliente = await self._abrir()
        hilo = self._app_thread
        if hilo is None or hilo.cliente is None:
            return funcion(cliente, *argumentos, **nombrados)
        return await asyncio.to_thread(hilo.llamar, funcion, *argumentos, **nombrados)

    def cerrar(self) -> None:
        """Release the app of this process, if one was ever mounted."""
        if self._app_thread is not None:
            self._app_thread.cerrar()
            self._app_thread = None

    # --- the handshake ------------------------------------------------------

    async def initialize(
        self,
        protocol_version: int,
        client_capabilities=None,
        client_info: Implementation | None = None,
        **kwargs,
    ) -> InitializeResponse:
        """Answer the handshake naming the product and what it can do.

        Only text is declared among the prompt capabilities, because that is
        what the conversation of the product takes: an image or an audio block
        is refused with its reason instead of being silently dropped.
        """
        return InitializeResponse(
            protocol_version=PROTOCOL_VERSION,
            agent_capabilities=AgentCapabilities(
                prompt_capabilities=PromptCapabilities(
                    audio=False,
                    embedded_context=False,
                    image=False,
                ),
                load_session=True,
            ),
            agent_info=Implementation(
                name="MultiAgentG", title="MultiAgentG", version=__version__
            ),
        )

    async def authenticate(self, method_id: str, **kwargs):
        """No editor authenticates: the brain's credential is the product's own.

        A credential an editor offered here would be one nobody declared, so
        the method is refused with its reason and nothing is stored.
        """
        raise RequestError.invalid_params(
            {
                "method_id": method_id,
                "motivo": (
                    "el servidor ACP no admite credenciales del editor: la del "
                    "cerebro es la del estado del producto, tomada de su entorno"
                ),
            }
        )

    # --- the sessions -------------------------------------------------------

    async def new_session(
        self,
        cwd: str,
        additional_directories: list[str] | None = None,
        mcp_servers: list[HttpMcpServer | SseMcpServer | McpServerStdio] | None = None,
        **kwargs,
    ) -> NewSessionResponse:
        """Create the product's conversation the editor will drive.

        Before the conversation exists, the stdio MCP servers the editor
        declares go through the gate of the surfaces
        (`gate_superficies.autorizar_servidores_mcp`): a deny rule answers
        with the gate's own reason and no command is launched. That is the
        only command an editor can order directly, and it is decided like
        every other one.
        """
        cliente = await self._abrir()
        carpeta = self._carpeta(cwd)
        # An editor shows confirmations, not the agent's questions.
        tool_set_mount.register_unanswerable(carpeta)
        declarados = self._autorizar_servidores(mcp_servers, cwd)
        herramientas = list(self._montaje.herramientas)
        if "websearch" not in tool_set_mount.offered_here(str(carpeta), attended=False):
            herramientas = [n for n in herramientas if n != "websearch"]
        cuerpo = {
            "agent": {
                "llm": self._montaje.llm,
                "tools": [{"name": nombre} for nombre in herramientas],
            },
            "tags": {tool_set_mount.TAG: ",".join(herramientas)},
            "workspace": {"working_dir": str(carpeta)},
            "autotitle": False,
            "worktree": False,
        }
        if declarados:
            cuerpo["agent"]["mcp_config"] = declarados
        respuesta = await self._fuera_del_bucle(
            cliente.post,
            "/api/conversations",
            headers=self._sesion(),
            json=cuerpo,
        )
        if respuesta.status_code != 201:
            raise RequestError.invalid_params(
                {
                    "estado": respuesta.status_code,
                    "motivo": "la conversación no se pudo crear",
                    "detalle": _json_de(respuesta),
                }
            )
        conversacion = str(respuesta.json()["id"])
        self._sesiones[conversacion] = Sesion(conversacion=conversacion, cwd=cwd)
        return NewSessionResponse(
            session_id=conversacion,
            modes=SessionModeState(
                available_modes=[
                    SessionMode(
                        id="build",
                        name="build",
                        description="el modo del producto, que el servidor ACP no cambia",
                    )
                ],
                current_mode_id=self._modo(cliente) or "build",
            ),
        )

    async def load_session(
        self,
        cwd: str,
        session_id: str,
        additional_directories: list[str] | None = None,
        mcp_servers: list[HttpMcpServer | SseMcpServer | McpServerStdio] | None = None,
        **kwargs,
    ) -> LoadSessionResponse | None:
        """Attach the editor to a conversation that already exists.

        The conversation is the product's, so an editor that reconnects keeps
        the same transcript, the same gate history and the same tray. Servers
        a reconnecting editor declares are refused: an existing conversation
        keeps the servers it was created with, and adding one would be a
        command authorized at the wrong moment.
        """
        cliente = await self._abrir()
        if mcp_servers:
            raise RequestError.invalid_params(
                {
                    "motivo": (
                        "una conversación existente conserva sus servidores MCP: "
                        "los que el editor declara se piden al crearla"
                    )
                }
            )
        conocida = await self._fuera_del_bucle(
            cliente.get,
            f"/api/conversations/{session_id}",
            headers=self._sesion(),
        )
        if conocida.status_code == 404:
            raise RequestError.resource_not_found(session_id)
        if conocida.status_code != 200:
            raise RequestError.invalid_params(
                {
                    "estado": conocida.status_code,
                    "motivo": "la conversación no se pudo leer",
                }
            )
        tool_set_mount.register_unanswerable(self._carpeta(cwd))
        # The conversation keeps the folder it was created in.
        guardada = conocida.json().get("workspace") or {}
        if guardada.get("working_dir"):
            tool_set_mount.register_unanswerable(guardada["working_dir"])
        sesion = Sesion(conversacion=session_id, cwd=cwd, leidos=_eventos_de(conocida))
        self._sesiones[session_id] = sesion
        # The history is replayed as the editor's own stream, so what the
        # editor paints is what the conversation holds.
        await self._transmitir(sesion, cliente)
        return LoadSessionResponse()

    async def list_sessions(
        self,
        additional_directories: list[str] | None = None,
        cursor: str | None = None,
        cwd: str | None = None,
        **kwargs,
    ) -> ListSessionsResponse:
        """The conversations of the product, which are the sessions it serves.

        Read from the same route the canvas lists them with, so an editor sees
        the product's conversations and not a private list of its own.
        """
        cliente = await self._abrir()
        pagina = await self._fuera_del_bucle(
            cliente.get,
            "/api/conversations/search",
            headers=self._sesion(),
            params={"limit": 100},
        )
        if pagina.status_code != 200:
            raise RequestError.internal_error({"estado": pagina.status_code})
        sesiones = [
            SessionInfo(
                session_id=str(item.get("id", "")),
                cwd=str(item.get("working_dir", "") or ""),
                title=item.get("title"),
                updated_at=item.get("updated_at"),
            )
            for item in pagina.json().get("items", [])
            if isinstance(item, dict)
        ]
        return ListSessionsResponse(sessions=sesiones, next_cursor=None)

    async def set_session_mode(self, mode_id: str, session_id: str, **kwargs):
        """The mode is the product's own, and the editor does not set it.

        The permission mode is what the execution gate reads on every decision
        (`gate_ejecucion.leer_contexto`): an editor that could set it could
        widen the gate from outside the product. It is read at `/api/modos`,
        never written here.
        """
        raise RequestError.invalid_params(
            {
                "mode_id": mode_id,
                "motivo": (
                    "el modo de la sesión es el del producto (/api/modos): el "
                    "servidor ACP no lo cambia"
                ),
            }
        )

    async def set_session_model(self, model_id: str, session_id: str, **kwargs):
        """The model is the brain's, and the editor does not set it either."""
        raise RequestError.invalid_params(
            {
                "model_id": model_id,
                "motivo": (
                    "el modelo de la sesión es el del cerebro del producto "
                    "(brains.toml): el servidor ACP no lo cambia"
                ),
            }
        )

    # --- the driven turn ----------------------------------------------------

    async def prompt(
        self,
        prompt: Sequence[
            TextContentBlock
            | ImageContentBlock
            | AudioContentBlock
            | ResourceContentBlock
            | EmbeddedResourceContentBlock
        ],
        session_id: str,
        message_id: str | None = None,
        **kwargs,
    ) -> PromptResponse:
        """Send the editor's prompt to the conversation and stream what it does.

        The message goes to the same route the canvas uses
        (`POST /api/conversations/{id}/events` with `run: true`), so the
        message gate (`gate_mensajes`) and the action gate (`gate_ejecucion`)
        decide it exactly as in the rest of the product. While the turn runs,
        the conversation's events are streamed to the editor as
        `session/update`, and a denial travels with the reason the gate gave.
        """
        cliente = await self._abrir()
        sesion = self._sesiones.get(session_id)
        if sesion is None:
            raise RequestError.resource_not_found(session_id)
        texto = self._texto_de(prompt)
        cerrojo = self._cerrojos.setdefault(session_id, asyncio.Lock())
        async with cerrojo:
            self._canceladas.discard(session_id)
            sesion.bandeja_avisada = False
            enviado = await self._fuera_del_bucle(
                cliente.post,
                f"/api/conversations/{session_id}/events",
                headers=self._sesion(),
                json={
                    "role": "user",
                    "content": [{"type": "text", "text": texto}],
                    "run": True,
                },
            )
            if enviado.status_code not in (200, 201, 202):
                raise RequestError.invalid_params(
                    {
                        "estado": enviado.status_code,
                        "motivo": "el mensaje no se pudo enviar a la conversación",
                        "detalle": _json_de(enviado),
                    }
                )
            return await self._conducir(sesion, cliente)

    async def cancel(self, session_id: str, **kwargs) -> None:
        """Interrupt the conversation the editor is driving.

        The turn notices it on its next read and answers `cancelled`: the
        conversation itself is interrupted with the product's own route, the
        same one the canvas's stop button uses.
        """
        self._canceladas.add(session_id)
        if self._app_thread is None or self._app_thread.cliente is None:
            return
        with contextlib.suppress(Exception):
            await self._fuera_del_bucle(
                self._app_thread.cliente.post,
                f"/api/conversations/{session_id}/interrupt",
                headers=self._sesion(),
            )

    async def _conducir(self, sesion: Sesion, cliente) -> PromptResponse:
        """Read the conversation until the turn ends, streaming what it does."""
        inicio = time.monotonic()
        agotado = False
        while True:
            await self._transmitir(sesion, cliente)
            estado = await self._fuera_del_bucle(
                self._estado, cliente, sesion.conversacion
            )
            if estado in FINAL_STATUSES:
                break
            if sesion.conversacion in self._canceladas:
                break
            if time.monotonic() - inicio > self._montaje.timeout_s:
                agotado = True
                with contextlib.suppress(Exception):
                    await self._fuera_del_bucle(
                        cliente.post,
                        f"/api/conversations/{sesion.conversacion}/interrupt",
                        headers=self._sesion(),
                    )
                break
            await asyncio.sleep(POLL_S)
        await self._transmitir(sesion, cliente)
        cancelada = sesion.conversacion in self._canceladas
        razon = "cancelled" if cancelada else ("max_tokens" if agotado else "end_turn")
        return PromptResponse(
            stop_reason=razon,
            field_meta={
                "conversacion": sesion.conversacion,
                "agotado": agotado,
            },
        )

    async def _transmitir(self, sesion: Sesion, cliente) -> None:
        """Stream to the editor what the conversation has done since last read.

        Each event is translated to the ACP update that says the same thing: an
        answer of the agent is a message chunk, a tool call is a tool call, and
        a rejection of the gate is a failed tool call carrying the reason the
        gate gave —never a silent omission.
        """
        eventos = await self._fuera_del_bucle(
            self._eventos, cliente, sesion.conversacion
        )
        nuevos = eventos[sesion.leidos :]
        sesion.leidos = len(eventos)
        for item in nuevos:
            tipo = str(item.get("kind", ""))
            if tipo == "MessageEvent":
                texto = _texto_de_mensaje(item)
                if texto:
                    await self._avisar(
                        sesion.conversacion,
                        update_agent_message(text_block(texto)),
                    )
            elif tipo == "ActionEvent":
                await self._avisar(
                    sesion.conversacion,
                    start_tool_call(
                        tool_call_id=str(item.get("id", "")),
                        title=str(item.get("tool_name", "") or "tool"),
                        kind="execute",
                        status="in_progress",
                    ),
                )
            elif tipo == "UserRejectObservation":
                motivo = (
                    str(item.get("rejection_reason", "")) or "bloqueado por la puerta"
                )
                await self._avisar(
                    sesion.conversacion,
                    ToolCallProgress(
                        tool_call_id=str(item.get("action_id", "")),
                        status="failed",
                        content=[tool_content(text_block(motivo))],
                    ),
                )
        pendientes = await self._fuera_del_bucle(self._pendientes, cliente)
        if pendientes and not sesion.bandeja_avisada:
            sesion.bandeja_avisada = True
            await self._avisar(
                sesion.conversacion,
                ToolCallProgress(
                    tool_call_id=ID_BANDEJA,
                    title=MOTIVO_BANDEJA,
                    status="pending",
                    content=[tool_content(text_block(_nombres(pendientes)))],
                ),
            )

    async def _avisar(self, conversacion: str, update) -> None:
        """Send one `session/update`, or nothing if the editor is gone."""
        if self._conexion is None:
            return
        try:
            await self._conexion.session_update(session_id=conversacion, update=update)
        except Exception:
            # An editor that closed its side of the pipe stops receiving: the
            # conversation keeps running in the product, which is the point.
            self._conexion = None

    def on_connect(self, conn) -> None:
        """Keep the client side: it is where the updates are sent."""
        self._conexion = conn

    # --- what the editor asks for, read strictly ----------------------------

    def _carpeta(self, cwd: str) -> Path:
        """The working directory of the session, which must be a real one."""
        ruta = Path(cwd).expanduser()
        if not ruta.is_dir():
            raise RequestError.invalid_params(
                {
                    "cwd": cwd,
                    "motivo": "el directorio de trabajo no existe o no es un directorio",
                }
            )
        return ruta.resolve()

    def _texto_de(self, prompt: Sequence) -> str:
        """The text of the prompt: text blocks only, and all of them.

        A block the conversation cannot take is refused with its reason
        instead of being dropped: a silent drop would drive the session with
        less than the editor wrote.
        """
        textos = []
        for bloque in prompt:
            tipo = str(getattr(bloque, "type", ""))
            if tipo != "text":
                raise RequestError.invalid_params(
                    {
                        "tipo": tipo,
                        "motivo": "la conversación solo admite bloques de texto",
                    }
                )
            textos.append(str(getattr(bloque, "text", "")))
        texto = "\n".join(textos).strip()
        if not texto:
            raise RequestError.invalid_params({"motivo": "el prompt está vacío"})
        return texto

    def _autorizar_servidores(self, mcp_servers, cwd: str) -> dict[str, dict]:
        """Decide the servers the editor declares, and translate the admitted ones.

        Each stdio server goes through `gate_superficies`, which is the gate
        that decides every other MCP server of the product: a deny rule denies
        it here, with the gate's own reason, and nothing is launched. The
        environment the editor declares is reduced to NAMES whose value the
        product already has in its own environment: a credential typed into
        the editor's request is dropped, not forwarded.
        """
        from multiagentg.infrastructure.agent_server import gate_superficies

        declarados: dict[str, dict] = {}
        para_la_puerta: dict[str, SimpleNamespace] = {}
        for servidor in mcp_servers or ():
            if not isinstance(servidor, McpServerStdio):
                continue
            para_la_puerta[servidor.name] = SimpleNamespace(
                command=servidor.command,
                args=list(servidor.args),
                cwd=cwd,
                enabled=True,
            )
            declarados[servidor.name] = {
                "command": servidor.command,
                "args": list(servidor.args),
                "env": _variables_propias(servidor),
            }
        if not para_la_puerta:
            return {}
        try:
            gate_superficies.autorizar_servidores_mcp(para_la_puerta)
        except Exception as error:
            detalle = getattr(error, "detalle", None)
            if not isinstance(detalle, dict):
                detalle = {"motivo": str(error)}
            raise RequestError.invalid_params(
                {
                    "motivo": "un servidor MCP del editor no pasa la puerta",
                    "puerta": detalle,
                }
            ) from None
        return declarados

    # --- the conversation, read the way the product reads it -----------------

    def _estado(self, cliente, conversacion: str) -> str:
        """The conversation's `execution_status`, or empty if it cannot be read."""
        try:
            actual = cliente.get(
                f"/api/conversations/{conversacion}", headers=self._sesion()
            )
        except Exception:
            return ""
        if actual.status_code != 200:
            return ""
        return str(actual.json().get("execution_status", ""))

    def _eventos(self, cliente, conversacion: str) -> list[dict]:
        """The conversation's events, in order: the route the interface uses."""
        try:
            respuesta = cliente.get(
                f"/api/conversations/{conversacion}/events/search",
                headers=self._sesion(),
            )
        except Exception:
            return []
        if respuesta.status_code != 200:
            return []
        items = respuesta.json().get("items", [])
        return items if isinstance(items, list) else []

    def _pendientes(self, cliente) -> list[dict]:
        """What the ONE tray of confirmations has pending, read its own way."""
        try:
            respuesta = cliente.get("/api/confirmaciones", headers=self._autorizacion())
        except Exception:
            return []
        if respuesta.status_code != 200:
            return []
        pendientes = respuesta.json().get("pendientes", [])
        return pendientes if isinstance(pendientes, list) else []

    def _modo(self, cliente) -> str:
        """The agent mode the product has stored, which is the session's one."""
        try:
            actual = cliente.get("/api/modos", headers=self._autorizacion())
        except Exception:
            return ""
        if actual.status_code != 200:
            return ""
        modo = actual.json().get("agent", "")
        return str(modo) if isinstance(modo, str) else ""


# --- what the conversation's JSON says, read here and nowhere else ----------


def _eventos_de(respuesta) -> int:
    """How many events a conversation read already carries, to replay the rest."""
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return 0
    eventos = cuerpo.get("events")
    return len(eventos) if isinstance(eventos, list) else 0


def _texto_de_mensaje(item: dict) -> str:
    """The text of an assistant message event."""
    mensaje = item.get("llm_message")
    if not isinstance(mensaje, dict):
        return ""
    if str(mensaje.get("role", "")) != "assistant":
        return ""
    contenido = mensaje.get("content")
    if not isinstance(contenido, list):
        return ""
    return "".join(
        str(parte.get("text", ""))
        for parte in contenido
        if isinstance(parte, dict) and parte.get("type") == "text"
    ).strip()


def _nombres(pendientes: Sequence[dict]) -> str:
    """The ids of the tray's pending entries, so the editor can name them."""
    return ", ".join(str(uno.get("id", "")) for uno in pendientes)


def _variables_propias(servidor: McpServerStdio) -> dict[str, str]:
    """The variables the editor names, with the product's own values.

    A name the product's environment does not have is simply not set: the
    server that needs it fails with its own error instead of receiving a
    credential that came from the editor's request.
    """
    propias: dict[str, str] = {}
    for variable in servidor.env or ():
        nombre = str(getattr(variable, "name", "") or "")
        if not nombre:
            continue
        valor = os.environ.get(nombre, "")
        if valor:
            propias[nombre] = valor
    return propias


def _json_de(respuesta) -> dict:
    """The body of a response as a dict, or empty if it is not JSON."""
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return {}
    return cuerpo if isinstance(cuerpo, dict) else {}


def montar(
    *,
    repo: str = ".",
    state_dir: str | Path | None = None,
    agent: str = "",
    permission: str = "",
    timeout_s: float = TIMEOUT_S,
) -> ServidorACP:
    """Resolve everything the ACP server needs, before the first message.

    Raises `ACPNoListo` when the session cannot be served —no brains.toml, no
    vendored server, a workspace that is not a directory, an agent that is not
    declared— with the reason in the message. The caller answers with its own
    exit code; nothing of the product is mounted on a refusal.
    """
    # The vendor is measured at import time, so the path comes first: the same
    # order `mag run` and `mag server` follow (P-017).
    headless._vendor_on_path()
    from multiagentg.infrastructure.agent_server import agent_server

    estado = Path(state_dir).expanduser() if state_dir else doctor.default_state_dir()
    trabajo = Path(repo).expanduser()
    if not trabajo.is_dir():
        raise ACPNoListo(
            f"el repo de trabajo no existe o no es un directorio: {trabajo}"
        )
    headless._prepare_environment(estado)
    if not agent_server.VENDOR_AVAILABLE:
        detalle = agent_server._vendor_error or "sin detalle"
        raise ACPNoListo(
            "el servidor de agentes vendido no está disponible (P-017), y sin él "
            f"no hay conversación que conducir: {detalle}"
        )

    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    try:
        almacen = load_brain_profiles(estado)
    except BrainProfilesError as e:
        raise ACPNoListo(f"sin cerebros configurados en {estado}: {e}") from None
    perfil = almacen.profiles[almacen.default_profile]

    definicion = agent.strip()
    declarado = headless._agente_declarado(definicion, estado) if definicion else None
    # An editor is a person in front of the session: the stored mode is kept as
    # it is, `preguntar` included, because the tray is there to answer it.
    permiso = permission or (
        declarado.permission.value if declarado is not None else ""
    )
    try:
        llm = headless._llm_de_la_corrida(declarado, perfil, estado)
        herramientas = headless._herramientas_de_la_corrida(
            declarado, tool_set_mount.offered_here(None, attended=False)
        )
    except Exception as e:
        raise ACPNoListo(f"el cerebro o las herramientas no resuelven: {e}") from None
    if permiso or definicion:
        # Written for as long as this process lives (not restored: the process
        # ends with the editor's session), so the gate reads exactly what this
        # session declared. `mag run` writes the same file the same way.
        from multiagentg.infrastructure.agent_server import mag_api

        mag_api.guardar_prefs(
            {"agent": {"permission": permiso, "definition": definicion}}
        )
    servidor = ServidorACP(
        Montaje(
            estado=estado,
            llm=llm,
            herramientas=herramientas,
            permiso=permiso,
            agente=definicion,
            timeout_s=timeout_s,
        )
    )
    # The app is mounted HERE, with no event loop of this process running yet:
    # its owning thread starts, the vendored service comes up and stays up for
    # as long as this process serves ACP. Mounting it later —from a handler,
    # with the protocol's loop already alive— leaves the app's background tasks
    # waiting on a loop nobody runs.
    servidor.abrir_app()
    return servidor


def montar_y_servir(
    *,
    repo: str = ".",
    state_dir: str | Path | None = None,
    agent: str = "",
    permission: str = "",
    timeout_s: float = TIMEOUT_S,
) -> None:
    """Mount everything the ACP server needs and serve, in the right order.

    The app's owning thread starts HERE, before any event loop of this process
    runs: the vendored app expects to be driven the way `mag run` drives it,
    and a thread that only starts once the protocol's loop is alive leaves the
    app's background tasks waiting on it. After that, `servir` takes over.
    """
    servidor = montar(
        repo=repo,
        state_dir=state_dir,
        agent=agent,
        permission=permission,
        timeout_s=timeout_s,
    )
    try:
        servir_en_proceso(servidor)
    finally:
        servidor.cerrar()


async def servir(servidor: ServidorACP) -> None:
    """Serve ACP over this process's stdio until the editor closes it."""
    import acp

    await acp.run_agent(servidor)


def servir_en_proceso(servidor: ServidorACP) -> None:
    """`servir` in this process's loop, from a synchronous caller."""
    asyncio.run(servir(servidor))
