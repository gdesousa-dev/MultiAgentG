"""The terminal client of the agent server (`mag tui`, P-112).

Layer: infrastructure. It speaks HTTP to the SAME server the product already
raises (`mag server` / `create_app`): there is no second server, no second
transport and no port of its own. Every route it calls is a route the canvas
already calls, with the same credentials:

- the vendored ones it reaches with `X-Session-API-Key`, the header the canvas
  uses (`vendor/agent-canvas/src/api/agent-server-config.ts`);
- our own (`/api/confirmaciones`, `/api/sesion`) with `Authorization: Bearer`,
  which is what they admit next to loopback (`infrastructure/api/security.py`,
  `infrastructure/api/aprobacion.py`);
- the MCP servers (P-126) with the three routes of the single writer of that
  manifest (`GET/POST/DELETE /api/mcp`) and the vendored probe of a candidate
  (`POST /api/mcp/test`, `/api/mcp/oauth/*`), which own the authentication.

Both headers carry the SAME session token, so the client sends the two on every
request and never needs to know which family a route belongs to.

Three decisions, all taken from what the product already does:

- **Loopback or nothing.** The destination URL is admitted only if it is a
  loopback authority, decided by the one function that already says what a
  local client is (`security.host_allowed`, P-059). A LAN name, a wildcard or a
  remote host is refused before any socket exists: the terminal interface opens
  no network of its own, exactly like the canvas.
- **The session key is read, never written.** It comes from the environment
  (`MAG_AUTH_TOKEN`, the variable the server still accepts for a hand-made
  launcher, P-075) and is removed from it the moment it is read, so nothing the
  TUI ever starts inherits it. It is never written to disk, to a log or to a
  message: it travels in headers only, and this module has no `print`, no
  `logging` and no exception text that could carry it.
- **The gate keeps governing.** Nothing here executes anything: the client only
  reads conversations and events, sends messages, answers the confirmation
  tray, and configures or removes MCP servers through the routes that write
  the manifest —and every action of the agent still passes through
  `gate_ejecucion` in the server, which is where the decision lives (P-021,
  P-044).
"""

import json
import os
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from multiagentg.domain.tool_set import TAG
from multiagentg.infrastructure.api.security import host_allowed

#: The header with which the vendored routes authenticate (the canvas's own).
HEADER_CLAVE = "X-Session-API-Key"
#: The environment variable the session key is read from. The server accepts it
#: in compatibility with launchers outside this repository (P-075) and it is
#: the same one here: the person who started the server knows it.
VARIABLE_TOKEN = "MAG_AUTH_TOKEN"
#: How long the answer of the two routes that start an agent is waited for. The
#: server answers them once it has built the agent's tools —git and, on Windows,
#: a PowerShell session—, which on a loaded machine takes minutes: the time of an
#: ordinary route reported as failed what the server was still doing.
PLAZO_MONTAJE_S = 300.0


class ErrorTui(RuntimeError):
    """A failed call: status and the server's detail, with no secret inside."""

    def __init__(self, status_code: int, detalle: str) -> None:
        super().__init__(detalle)
        self.status_code = status_code
        self.detalle = detalle


class SinToken(RuntimeError):
    """There is no session key to authenticate with, and the message says how."""


@dataclass(frozen=True)
class AccionPendiente:
    """An action of the agent that nothing has answered: what a confirmation is
    about."""

    id: str
    herramienta: str
    #: Each argument of the action as text, in the order the agent gave them.
    argumentos: tuple[tuple[str, str], ...]


def asegurar_loopback(url: str) -> str:
    """The base URL of a loopback server, or `ValueError` if it is not one.

    Only `http` on `127.0.0.1`, `::1` or `localhost` is a destination of this
    product (the decision is `security.host_allowed`, the same one the HTTP
    middleware and the WebSocket handshake make, P-059). Everything else —a
    LAN address, a remote name, another scheme— is refused here, before a
    socket exists.
    """
    texto = (url or "").strip()
    if not texto:
        raise ValueError("falta la dirección del servidor")
    try:
        parsed = urlsplit(texto)
    except ValueError as e:
        raise ValueError(f"dirección del servidor no válida: {e}") from e
    if parsed.scheme != "http":
        raise ValueError(
            f"la interfaz de terminal habla con el servidor local por http, "
            f"no por {parsed.scheme or 'ningún esquema'}"
        )
    if not host_allowed(parsed.netloc):
        raise ValueError(
            f"el servidor ha de ser de loopback (127.0.0.1, ::1 o localhost): "
            f"{parsed.hostname or parsed.netloc!r} no lo es"
        )
    base = f"{parsed.scheme}://{parsed.netloc}"
    return base.rstrip("/")


def token_de_entorno(
    entorno: MutableMapping[str, str] | None = None, variable: str = VARIABLE_TOKEN
) -> str:
    """The session key from the environment, taken out of it as it is read.

    `MAG_AUTH_TOKEN` is where the server still accepts it for a launcher of
    the owner's making (P-075). It is removed from the environment the moment
    it is read, so no child of this process inherits it —the same rule the
    server follows. An absent or blank variable is `SinToken`: the message
    says where the key comes from, never the key itself.
    """
    fuente = os.environ if entorno is None else entorno
    valor = (fuente.get(variable) or "").strip()
    fuente.pop(variable, None)
    if not valor:
        raise SinToken(
            "sin clave de sesión: el servidor la entrega por el canal privado "
            "a quien lo lanza (P-075), y quien lo lanza la conoce. Pásala a la "
            f"interfaz de terminal por la variable de entorno {variable}, "
            "nunca por la línea de órdenes ni por un fichero."
        )
    return valor


def _texto_de_mensaje(mensaje: Mapping[str, Any]) -> str:
    """The text of a message event, if it has any.

    An event of the conversation carries its message in `llm_message`
    (`{"role", "content": [{"type": "text", "text": ...}]}`), which is what
    the headless run reads too (`headless._assistant_texts`). Anything that is
    not that shape is not text to show.
    """
    contenido = mensaje.get("content")
    if not isinstance(contenido, list):
        return ""
    return "".join(
        str(parte.get("text", ""))
        for parte in contenido
        if isinstance(parte, Mapping) and parte.get("type") == "text"
    ).strip()


def _accion_de(evento: Mapping[str, Any]) -> AccionPendiente:
    """A pending `ActionEvent` as the terminal shows and compares it."""
    identificador = evento.get("id")
    herramienta = evento.get("tool_name")
    accion = evento.get("action")
    if not (
        isinstance(identificador, str)
        and identificador
        and isinstance(herramienta, str)
        and isinstance(accion, Mapping)
    ):
        raise ErrorTui(0, "acción pendiente no válida en el historial")
    return AccionPendiente(
        identificador,
        herramienta,
        tuple(
            (
                str(nombre),
                valor
                if isinstance(valor, str)
                else json.dumps(valor, ensure_ascii=False),
            )
            for nombre, valor in accion.items()
            # `kind` is the class of the action. Every argument is shown: an
            # empty or a false one is part of what is allowed too.
            if nombre != "kind"
        ),
    )


def mensajes_de_eventos(
    eventos: Iterable[Mapping[str, Any]],
) -> list[dict[str, str]]:
    """The messages of a transcript, role and text, in order.

    Only a `MessageEvent` carries a message of the conversation; an action of
    the agent is not one and is not shown as one. The message comes in
    `llm_message` (`{"role", "content": [{"type": "text", "text": ...}]}`),
    which is the same shape the headless run reads when it is over.
    """
    salida: list[dict[str, str]] = []
    for evento in eventos:
        if not isinstance(evento, Mapping) or evento.get("kind") != "MessageEvent":
            continue
        mensaje = evento.get("llm_message")
        if not isinstance(mensaje, Mapping):
            continue
        rol = str(mensaje.get("role", ""))
        if rol not in ("user", "assistant"):
            continue
        texto = _texto_de_mensaje(mensaje)
        if texto:
            salida.append({"role": rol, "text": texto})
    return salida


class ClienteTui:
    """The terminal's client of the agent server: loopback, one token, no more.

    One instance per interface session. It carries the session key in the two
    headers the server admits and nothing else: no cookie, no second
    credential. Every method is one route of the same app the canvas talks to.
    """

    #: The `--tools` of this run of the interface; empty keeps the default set.
    tools: tuple[str, ...] = ()

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_s: float = 15.0,
    ) -> None:
        self.base = asegurar_loopback(base_url)
        self._token = token.strip()
        self._plazo_s = timeout_s
        #: The events already read of each conversation (`eventos`).
        self._leidos: dict[str, list[dict[str, Any]]] = {}
        if not self._token:
            raise SinToken("la clave de sesión no puede ir vacía")
        self._cliente = httpx.Client(
            base_url=self.base,
            timeout=timeout_s,
            trust_env=False,
            headers={
                "authorization": f"Bearer {self._token}",
                HEADER_CLAVE: self._token,
            },
        )

    def close(self) -> None:
        self._cliente.close()

    def __enter__(self) -> "ClienteTui":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- How the client talks -------------------------------------------------

    def _get(self, ruta: str, params: Mapping[str, Any] | None = None) -> Any:
        return self._enviar("GET", ruta, params=params)

    def _post(self, ruta: str, json: Any = None) -> Any:
        return self._enviar("POST", ruta, json=json)

    def _arrancar(self, ruta: str, json: Any) -> Any:
        """A POST the server answers once it has built the agent."""
        plazo = httpx.Timeout(self._plazo_s, read=PLAZO_MONTAJE_S)
        return self._enviar("POST", ruta, json=json, plazo=plazo)

    def _borrar(self, ruta: str) -> Any:
        return self._enviar("DELETE", ruta)

    def _enviar(
        self,
        metodo: str,
        ruta: str,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        plazo: httpx.Timeout | None = None,
    ) -> Any:
        try:
            respuesta = self._cliente.request(
                metodo,
                ruta,
                params=dict(params or {}),
                json=json,
                timeout=httpx.USE_CLIENT_DEFAULT if plazo is None else plazo,
            )
        except httpx.HTTPError as e:
            raise ErrorTui(0, f"{metodo} {ruta}: {type(e).__name__}: {e}") from e
        if respuesta.status_code >= 400:
            raise ErrorTui(respuesta.status_code, _detalle_de(respuesta))
        if not respuesta.content:
            return None
        return respuesta.json()

    # --- The server, and what it already has ---------------------------------

    def informacion(self) -> dict[str, Any]:
        """`GET /api/server_info`: the same public probe the CLI makes."""
        datos = self._get("/api/server_info")
        return datos if isinstance(datos, dict) else {}

    def conversaciones(self, hasta: str = "", limit: int = 50) -> list[dict[str, Any]]:
        """The list of conversations: the vendored route the canvas reads.

        The most recent `limit`, and with `hasta` as many more pages as it takes
        to reach that conversation: not being in the answer then says that it
        does not exist, never that a page stopped short of it. A page that is
        not what the route answers is an error, not a shorter list.
        """
        return self._paginas(
            "/api/conversations/search",
            {"limit": limit},
            basta=lambda leidas: (
                not hasta or any(str(c.get("id")) == hasta for c in leidas)
            ),
        )

    def conversacion(self, conversacion: str) -> dict[str, Any]:
        """One conversation: its status, its title and its policy."""
        datos = self._get(f"/api/conversations/{conversacion}")
        return datos if isinstance(datos, dict) else {}

    def _paginas_de_eventos(
        self, conversacion: str, orden: str, desde: str = ""
    ) -> list[dict[str, Any]]:
        """Every page of the events route from the event `desde` on, in `orden`.

        The route answers at most 100 a page (`le=100`).
        """
        return self._paginas(
            f"/api/conversations/{conversacion}/events/search",
            {"limit": 100, "sort_order": orden},
            desde,
        )

    def _paginas(
        self,
        ruta: str,
        base: Mapping[str, Any],
        desde: str = "",
        basta: Callable[[list[dict[str, Any]]], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """The pages of a search route from `desde` on, until there are no more
        or `basta` says that what was read is enough.

        Each page says at which item the next one starts. A page that is not
        what the route answers is an error: read as empty, it would hide what
        there is.
        """
        leidos: list[dict[str, Any]] = []
        pedidas: set[str] = set()
        pagina = desde
        while True:
            params = dict(base)
            if pagina:
                params["page_id"] = pagina
            datos = self._get(ruta, params=params)
            items = datos.get("items") if isinstance(datos, Mapping) else None
            siguiente = (
                datos.get("next_page_id") if isinstance(datos, Mapping) else None
            )
            if (
                not isinstance(items, list)
                or not all(isinstance(item, Mapping) for item in items)
                or not isinstance(siguiente, str | None)
            ):
                raise ErrorTui(0, f"GET {ruta}: página no válida")
            leidos.extend(items)
            if not siguiente or (basta is not None and basta(leidos)):
                return leidos
            if siguiente in pedidas:
                raise ErrorTui(0, f"GET {ruta}: la página se repite")
            pedidas.add(siguiente)
            pagina = siguiente

    def eventos(self, conversacion: str) -> list[dict[str, Any]]:
        """Every event of a conversation, in order, reading only what is new.

        The route is the same one the headless run reads when it is over, the
        vendor's own list, oldest first. What was read is kept and the next read
        starts at its last event: the history only grows, and if that event is
        not what comes back first it is read whole again.
        """
        leidos = self._leidos.get(conversacion, [])
        ultimo = str(leidos[-1].get("id") or "") if leidos else ""
        nuevos = self._paginas_de_eventos(conversacion, "TIMESTAMP", ultimo)
        if ultimo:
            if nuevos and nuevos[0].get("id") == ultimo:
                nuevos = nuevos[1:]
            else:
                leidos, nuevos = (
                    [],
                    self._paginas_de_eventos(conversacion, "TIMESTAMP"),
                )
        leidos = [*leidos, *nuevos]
        self._leidos[conversacion] = leidos
        return list(leidos)

    def transcripcion(self, conversacion: str) -> list[dict[str, str]]:
        """The messages of a conversation, role and text, in order.

        The route is the same one the headless run reads when it is over
        (`/api/conversations/{id}/events/search`): the vendor's own list, so
        what the terminal shows is what the canvas shows.
        """
        return mensajes_de_eventos(self.eventos(conversacion))

    def acciones_pendientes(self, conversacion: str) -> tuple[AccionPendiente, ...]:
        """The actions of the agent that nothing has answered yet, in order.

        They are what a conversation waiting for confirmation waits about. The
        route that answers it takes no id of its own, so the terminal shows
        these and compares them again before sending. Read newest first: the
        answer to an action is then seen before the action.
        """
        contestadas: set[object] = set()
        llamadas: set[object] = set()
        pendientes: list[AccionPendiente] = []
        for evento in self._paginas_de_eventos(conversacion, "TIMESTAMP_DESC"):
            tipo = evento.get("kind")
            if tipo in ("ObservationEvent", "UserRejectObservation"):
                contestadas.add(evento.get("action_id"))
            elif tipo == "AgentErrorEvent":
                llamadas.add(evento.get("tool_call_id"))
            elif (
                tipo == "ActionEvent"
                and evento.get("action") is not None
                and evento.get("id") not in contestadas
                and evento.get("tool_call_id") not in llamadas
            ):
                pendientes.append(_accion_de(evento))
        return tuple(reversed(pendientes))

    def sesion_viva(self) -> dict[str, Any]:
        """`GET /api/sesion`: where the server left the user (P-118)."""
        datos = self._get("/api/sesion")
        return datos if isinstance(datos, dict) else {}

    # --- The conversation's life ------------------------------------------------

    def perfiles_de_agente(self) -> list[dict[str, Any]]:
        """The agent profiles of the server: the LLM the agent will use lives in them.

        `llm_agente` keeps the profile in sync with the brain chosen in
        `brains.toml` (P-053, P-110), and the canvas offers the same list
        when it starts a conversation.
        """
        pagina = self._get("/api/agent-profiles")
        perfiles = pagina.get("profiles") if isinstance(pagina, Mapping) else None
        return [p for p in perfiles or [] if isinstance(p, Mapping)]

    def crear(self, directorio: str, primer_mensaje: str = "") -> str:
        """Start a conversation over the brain the server already has.

        The body is the one the canvas itself sends: the workspace, the first
        message and the `agent_profile_id` of the active agent profile, so the
        agent takes its LLM from the server's own store —the brain
        `brains.toml` chose (P-053, P-110)— and not from anything this client
        decides. When the server declares no active profile, the first of the
        list is used, which is the order the canvas lists them in.
        """
        perfil = ""
        try:
            ajustes = self._get("/api/settings")
            perfil = str(ajustes.get("active_agent_profile_id") or "")
        except ErrorTui:
            perfil = ""
        if not perfil:
            perfiles = self.perfiles_de_agente()
            if not perfiles:
                raise ErrorTui(
                    0,
                    "el servidor no tiene ningún perfil de agente: elige un "
                    "cerebro (mag brain) antes de abrir la interfaz de terminal",
                )
            perfil = str(perfiles[0].get("id") or "")
        cuerpo: dict[str, Any] = {
            "agent_profile_id": perfil,
            "workspace": {"working_dir": directorio},
        }
        if primer_mensaje:
            cuerpo["initial_message"] = {
                "role": "user",
                "content": [{"type": "text", "text": primer_mensaje}],
                "run": True,
            }
        if self.tools:
            # The server narrows the conversation to these (spec 043).
            cuerpo["tags"] = {TAG: ",".join(self.tools)}
        datos = self._arrancar("/api/conversations", cuerpo)
        conversacion = str(datos.get("id", "")) if isinstance(datos, Mapping) else ""
        if not conversacion:
            raise ErrorTui(0, "el servidor no devolvió el id de la conversación")
        return conversacion

    def enviar(self, conversacion: str, texto: str) -> None:
        """Send a message to the conversation and let the agent run."""
        self._arrancar(
            f"/api/conversations/{conversacion}/events",
            {
                "role": "user",
                "content": [{"type": "text", "text": texto}],
                "run": True,
            },
        )

    def responder(self, conversacion: str, aceptar: bool, motivo: str = "") -> None:
        """Answer the confirmation the open conversation is waiting for.

        It is the vendor's own route, the one the canvas answers its
        accept/reject buttons with (`respond_to_confirmation`). The gate
        stopped the action in the server (P-021); here the person in front of
        the terminal says yes or no, with the same single use as the tray.
        """
        self._post(
            f"/api/conversations/{conversacion}/events/respond_to_confirmation",
            json={"accept": aceptar, "reason": motivo},
        )

    def responder_pregunta(self, clave: str, opcion: str) -> None:
        """Answer the agent's question with the chosen option (P-123).

        The question travels through the SAME tray: `POST
        /api/confirmaciones/<id>` with `{"opcion": ...}` in the body, the same
        route that approves anything else and the one the canvas answers its
        buttons with. An approval with no option answers nothing —the server
        refuses it (400), because approving without choosing would be a silent
        bypass of the choice the agent asked for— and an option that is not
        this question's answers nothing either.
        """
        self._post(
            f"/api/confirmaciones/{clave}",
            json={"opcion": opcion},
        )

    # --- The tray (P-044) -------------------------------------------------------

    def bandeja(self) -> list[dict[str, Any]]:
        """Every confirmation still waiting, with its routes to resolve it.

        A question of the agent (P-123) also waits here: its entry carries its
        origin (`pregunta`) and its `opciones`, so the interface paints one
        way of answering per option instead of an approve/deny.
        """
        datos = self._get("/api/confirmaciones")
        pendientes = datos.get("pendientes") if isinstance(datos, Mapping) else None
        if not isinstance(pendientes, list) or not all(
            isinstance(p, Mapping) for p in pendientes
        ):
            # A tray that cannot be read is not an empty one.
            raise ErrorTui(0, "GET /api/confirmaciones: respuesta no válida")
        return pendientes

    def aprobar(self, clave: str, recordar: bool = False) -> None:
        """Approve a pending one: the request that got the 409 goes, once.

        `recordar` is "always": the server keeps it as a permission of the user.
        """
        cuerpo = {"recordar": True} if recordar else None
        self._post(f"/api/confirmaciones/{clave}", json=cuerpo)

    def permisos_ofrecidos(self, conversacion: str) -> list[dict[str, str]]:
        """What "always" would grant to a waiting conversation; empty if nothing."""
        datos = self._get(f"/api/confirmaciones/conversaciones/{conversacion}")
        permisos = datos.get("permisos") if isinstance(datos, dict) else None
        return permisos if isinstance(permisos, list) else []

    def permitir_siempre(self, conversacion: str) -> None:
        """Remember what the waiting conversation asks for; accept it apart."""
        self._post(f"/api/confirmaciones/conversaciones/{conversacion}/siempre")

    def denegar(self, clave: str) -> None:
        """Deny it: it leaves the tray and nothing is remembered as refused."""
        self._post(f"/api/confirmaciones/{clave}/denegar")

    # --- Undo and redo of the conversation's steps (P-114) -----------------------

    def deshacer(self, conversacion: str) -> dict[str, Any]:
        """`POST /api/deshacer/deshacer`: undo one step of this conversation.

        The conversation travels in the JSON body (never as a query
        parameter) and the backend moves the pointer, the tree and the
        record together (P-114): this client only names it and reads the
        validated answer, never a history of its own.
        """
        return self._operacion_de_historial("deshacer", conversacion)

    def rehacer(self, conversacion: str) -> dict[str, Any]:
        """`POST /api/deshacer/rehacer`: redo the next step of this conversation."""
        return self._operacion_de_historial("rehacer", conversacion)

    def _operacion_de_historial(
        self, sentido: str, conversacion: str
    ) -> dict[str, Any]:
        """One undo or redo, through its route and only with a valid answer."""
        try:
            datos = self._post(
                f"/api/deshacer/{sentido}", json={"conversation": conversacion}
            )
        except ValueError as e:
            # A 2xx whose body is not JSON: the route answered, but not with
            # the product's shape. HTTP and transport failures already left
            # as `ErrorTui` with their own status and detail.
            raise ErrorTui(0, "invalid history response") from e
        return _validar_historial(datos, sentido)

    # --- The MCP servers (P-126) ---------------------------------------------------

    def servidores_mcp(self) -> list[dict[str, Any]]:
        """The configured MCP servers: `GET /api/mcp`, with never a secret.

        The manifest is the vendor's own settings store and its ONE writer is
        `infrastructure/mcp/configuracion.py`, reached here by the same route
        the canvas reads. Each entry carries the name, the transport, the
        destination and the auth STRATEGY: the value of a credential never
        comes back out of the store, so a terminal cannot paint it.
        """
        datos = self._get("/api/mcp")
        servidores = datos.get("servidores") if isinstance(datos, Mapping) else None
        return [s for s in servidores or [] if isinstance(s, Mapping)]

    def agregar_mcp(self, cuerpo: Mapping[str, Any]) -> dict[str, Any]:
        """Configure one: `POST /api/mcp`, the same route the canvas posts.

        There is no second writer: the body is the one
        `configuracion.peticion_del_cuerpo` validates, so what the terminal
        connects is written by the same door as the CLI's `mag mcp add` and
        the canvas's form. The server answers with the view of what it wrote,
        never with the secret the body may have carried.
        """
        datos = self._post("/api/mcp", json=dict(cuerpo))
        servidor = datos.get("servidor") if isinstance(datos, Mapping) else None
        return dict(servidor) if isinstance(servidor, Mapping) else {}

    def quitar_mcp(self, nombre: str) -> None:
        """Disconnect one: `DELETE /api/mcp/{nombre}`, the writer's own delete.

        The name travels percent-encoded in the path, because a name is read
        off the wire: nothing of what the server said can widen the route.
        """
        self._borrar(f"/api/mcp/{quote(nombre, safe='')}")

    def probar_mcp(self, cuerpo: Mapping[str, Any]) -> dict[str, Any]:
        """`POST /api/mcp/test`: the VENDORED probe of a candidate server.

        It opens the connection, lists the tools and tears it down without
        writing anything to the manifest, and it answers 200 with `ok: false`
        when the candidate does not connect —a failed probe is an answer, not
        an error of the server. What comes back is painted as it comes.
        """
        datos = self._post("/api/mcp/test", json=dict(cuerpo))
        return dict(datos) if isinstance(datos, Mapping) else {}

    def empezar_oauth_mcp(self, cuerpo: Mapping[str, Any]) -> dict[str, Any]:
        """`POST /api/mcp/oauth/start`: the vendored OAuth probe of a candidate.

        It answers the `job_id` the vendored routes follow the exchange with
        and the authorization URL the person has to open. This client starts
        the job and then READS its state: it does not walk the exchange
        itself, because the vendored routes own it.
        """
        datos = self._post("/api/mcp/oauth/start", json=dict(cuerpo))
        return dict(datos) if isinstance(datos, Mapping) else {}

    def estado_oauth_mcp(self, tarea: str) -> dict[str, Any]:
        """`GET /api/mcp/oauth/status/{job_id}`: the state, as the route says it.

        The state is one of the vendor's (`pending`, `authorizing`,
        `succeeded`, `failed`) and it is painted as that word, never redrawn
        by this client.
        """
        datos = self._get(f"/api/mcp/oauth/status/{quote(tarea, safe='')}")
        return dict(datos) if isinstance(datos, Mapping) else {}

    def enviar_callback_oauth_mcp(
        self, tarea: str, callback_url: str
    ) -> dict[str, Any]:
        """`POST /api/mcp/oauth/callback/{job_id}`: the pasted callback URL.

        The URL the person copied from the browser's redirect goes in the
        body, exactly as the vendored route expects it
        (`{"callback_url": ...}`), never in the path, an argument list or a
        log. What comes back is the job's state, read as it is.
        """
        datos = self._post(
            f"/api/mcp/oauth/callback/{quote(tarea, safe='')}",
            json={"callback_url": callback_url},
        )
        return dict(datos) if isinstance(datos, Mapping) else {}


def _es_entero(valor: Any) -> bool:
    """An integer of the product, never a boolean (which Python counts as one)."""
    return isinstance(valor, int) and not isinstance(valor, bool)


def _validar_historial(datos: Any, sentido: str) -> dict[str, Any]:
    """The answer of an undo or redo, only when it has the promised shape.

    The route answers `Resultado.respuesta()`: the direction it moved, the
    step it moved over, the stash entry with the state that was set aside,
    the message for the person, the pointer and the limit of the history.
    Only those fields are read, and only in their types: a missing one, or
    one of another type (a boolean where an integer belongs, a step that is
    not an object), is not a success this terminal can paint. The detail is
    fixed and carries no value of the body, because it is shown: a
    malformed answer must not leak what it said through the error.
    """
    if not isinstance(datos, dict):
        raise ErrorTui(0, "invalid history response")
    paso = datos.get("paso")
    if datos.get("sentido") != sentido:
        raise ErrorTui(0, "invalid history response")
    if not isinstance(paso, dict) or not isinstance(paso.get("id"), str):
        raise ErrorTui(0, "invalid history response")
    if not _es_entero(datos.get("punto")) or not _es_entero(datos.get("limite")):
        raise ErrorTui(0, "invalid history response")
    if not isinstance(datos.get("resguardo"), str) or not isinstance(
        datos.get("aviso"), str
    ):
        raise ErrorTui(0, "invalid history response")
    return datos


def _detalle_de(respuesta: httpx.Response) -> str:
    """The server's reason, as text and without any secret of ours in it."""
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return respuesta.text.strip()[:300] or f"HTTP {respuesta.status_code}"
    if isinstance(cuerpo, Mapping):
        detalle = cuerpo.get("detail", cuerpo)
        if isinstance(detalle, Mapping):
            # A dict detail (the gate's 409) already says everything it says
            # to the canvas; keep it readable in one line.
            import json

            return json.dumps(detalle, ensure_ascii=False)[:300]
        return str(detalle)[:300]
    return str(cuerpo)[:300]
