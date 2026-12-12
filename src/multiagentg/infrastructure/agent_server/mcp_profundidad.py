"""The depth of an MCP server, through the ONE adapter the product has (B-11).

The vendored tree opens MCP servers through `create_mcp_tools`
(`vendor/openhands/sdk/mcp/utils.py:315`), and everything below goes through
that one factory: there is no second client here, no second protocol, no second
normalization of a server. What was missing is what a server declares and never
got read, and this module reads it:

- **the deadline of each server.** `create_mcp_tools` takes ONE `timeout` for
  the whole config, and the conversation passes a global one
  (`vendor/openhands/sdk/conversation/impl/local_conversation.py:124` and
  `:1383`: `_RUNTIME_MCP_TIMEOUT_SECS = 30`). Here each server is opened on its
  own, with the deadline it declares (`domain.mcp_profundidad.plazo_de`), so a
  slow server cannot hold the turn of a fast one and a fast one is not dropped
  for being slower than the slowest;
- **the transport a server did not declare.** A server with an address and no
  transport is left without one, which is what the vendored model accepts
  (`MCPServer.transport` is optional) and what fastmcp reads the address to
  resolve (`fastmcp.mcp_config.infer_transport_type_from_url`): streamable HTTP
  or SSE. Declaring `auto` resolves to no transport here, and the address
  decides;
- **a stable name per tool.** fastmcp namespaces a tool only when its transport
  mounts several servers (`fastmcp/client/transports/config.py:39`), so the
  same tool was called `alpha` with one server configured and `uno_alpha` with
  two —and every rule of `permisos.toml` naming it followed that drift. Each
  tool is named `<server>_<tool>` here, always, and the P-042 identity the gate
  builds stays `mcp:<server>:<tool>`;
- **reused connections, one per server.** The openings are grouped
  (`GrupoMcp`): the tools of a server, its resources and its instructions all
  go through the ONE client that server's own deadline opened, and the group is
  closed when the conversation closes its tools;
- **the elicitation of a server.** A server may ask the user for data. The
  request arrives on the client's own event loop, so the wait for the answer
  leaves that loop (`anyio.to_thread.run_sync`) and the question is asked in
  the ONE tray of pending confirmations (`gate_ejecucion.Confirmaciones`,
  P-044), the same one a bash command, an MCP server, a hook and the question
  tool use. A form whose fields are choices is answered field by field; a form
  that needs free text is declined with the reason, because the tray carries a
  choice (`Confirmaciones.responder` answers with an option that belongs to the
  question);
- **the session `_meta`.** Every request that carries one —a tool call and a
  resource read— travels with the server it is for and the session it belongs
  to in the request's `_meta`, so a server that logs or audits sees which
  session of which product is talking to it;
- **the instructions of a server.** The handshake of a server may carry
  instructions for the model. They are read from the connection that got them
  and appended to the system prompt where the vendored agent already puts its
  suffix (`AgentContext.system_message_suffix`), so they are not a second
  prompt and not a message pretending to be one;
- **the resources of a server as their own action.** A resource is a thing the
  server holds and the model reads. Each one is exposed as a tool of its own
  name (`<server>_resource_<name>`), so the gate gives it its own identity
  (`mcp:<server>:resource_<name>`) and a rule can name it without naming the
  tools of that server.

**How it is installed.** The vendor decides who builds the tools
(`openhands.agent_server.conversation_service.get_instance` →
`create_settings_backed_mcp_tool_provider`), which client class the one factory
uses (`openhands.sdk.mcp.utils.MCPClient`, a module-level name) and where a
conversation takes its runtime tools
(`LocalConversation._runtime_mcp_tools_for_agent`). All three are substituted
at runtime here, idempotently, WITHOUT editing `vendor/`: the same technique
`gate_superficies` uses to put every MCP server through the surfaces gate. The
OAuth token storage of the settings store is kept —the credentials of a server
stay where B-10 encrypted them— and every server still goes through
`autorizar_servidores_mcp`, because the openings below are `create_mcp_tools`
calls and that factory is already wrapped (`gate_superficies.py:121-134`).
A server the gate refuses is NOT left out with the rest of the failures: its
`EjecucionNoAutorizada` reaches whoever asked for the tools, because reading
it as one more dead server would open the server without asking and leave the
request with no confirmation to offer.

Layer: infrastructure. It talks to processes and to the network through the
client the vendored SDK already builds, and it writes into an agent's prompt.
"""

import functools
import logging
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import anyio
import mcp.types

from multiagentg.domain.mcp_profundidad import (
    PLAZO_POR_DEFECTO_S,
    ServidorMcpInvalido,
    instrucciones_limpias,
    nombre_de_herramienta,
    nombre_de_recurso,
    plazo_de,
)
from multiagentg.domain.secretos import hallazgos

if TYPE_CHECKING:  # pragma: no cover - only the checker sees the base.
    from openhands.sdk.mcp.client import MCPClient

    # The vendored client as the base of the mixin, for the checker only: at
    # runtime the vendor may not be imported yet, and the mixin is joined to it
    # in `_subclase_de_cliente`.
    _BaseDeCliente: Any = MCPClient
else:
    _BaseDeCliente = object

logger = logging.getLogger(__name__)

#: The mark that makes every hook of this module idempotent. Same idea, same
#: name, as `gate_superficies._MARCA`: a second installation must not wrap
#: twice, and a wrapped function must be recognizable as wrapped.
_MARCA = "_mag_mcp_profundidad"

#: The key of the session metadata that travels in every request's `_meta`. It
#: is a name of this product, so a server that reads it knows who is asking
#: without a second convention.
META_PRODUCTO = "multiagentg"

#: How often the waiting worker looks at the tray again. The tray is in this
#: process's memory: this is about not spinning, not about a remote service.
_INTERVALO_S = 0.25

#: How long a field of an elicitation form may be waited for. The tray's own
#: expiry is the one that applies; this is the answer when the tray cannot be
#: read (`_espera_por_defecto` always reads it first).
_DE_BANDEJA = 300.0

#: The default length of a resource read, when nothing better is known.
_PLAZO_LECTURA_S = 300.0


# --------------------------------------------------------------------------
# What a connection says about itself
# --------------------------------------------------------------------------


def _servidor_del_transporte(transporte: Any) -> str:
    """The server a transport is for, read from its config (one server).

    A client built from a config with ONE server is a client of that server:
    that is what the openings below build. Read by attribute, so nothing here
    needs the vendor imported.
    """
    config = getattr(transporte, "config", None)
    servidores = getattr(config, "mcpServers", None) or {}
    nombres = [str(nombre) for nombre in servidores]
    return nombres[0] if len(nombres) == 1 else ""


def _servidor_de_la_apertura(args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> str:
    """The server a client is being opened for, from what it was opened with.

    The ONE factory opens a client with the config of ONE server as its first
    argument (`openhands.sdk.mcp.utils.create_mcp_tools`), so that argument
    names its server directly; a client opened some other way carries a
    transport instead, and a transport says it through its config. Either way
    the answer is the name of the ONE server, or "" when there is no telling.
    """
    entrada = args[0] if args else kwargs.get("transport")
    servidores = getattr(entrada, "mcpServers", None)
    if isinstance(servidores, Mapping) and len(servidores) == 1:
        return str(next(iter(servidores)))
    return _servidor_del_transporte(entrada)


def servidor_del_cliente(cliente: Any) -> str:
    """The server a client is connected to, or "" when it cannot be told."""
    return _servidor_del_transporte(getattr(cliente, "transport", None))


def _sesion_del_transporte(transporte: Any) -> str:
    """The session id a connection holds, or "" when the transport has none.

    The ONE factory opens a client from a config with ONE server, and the
    transport the adapter builds for it is the one that carries the session:
    the id the server answered the handshake with. It is read through the
    transport the client holds and through the one THAT one holds, because the
    config transport of a single server delegates to it.
    """
    for candidato in (transporte, getattr(transporte, "transport", None)):
        obtener = getattr(candidato, "get_session_id", None)
        if not callable(obtener):
            continue
        try:
            sesion = obtener()
        except Exception:  # pragma: no cover - transport without a session yet
            continue
        if sesion:
            return str(sesion)
    return ""


def instrucciones_del_cliente(cliente: Any) -> str:
    """What the server said at the handshake, ready for a prompt.

    The instructions travel in the result of `initialize` and are the ONE place
    the MCP protocol puts guidance for the model. Nothing is invented for a
    server that did not say anything.
    """
    resultado = getattr(cliente, "initialize_result", None)
    texto = getattr(resultado, "instructions", None)
    if not isinstance(texto, str):
        return ""
    return instrucciones_limpias(texto)


def encabezado_de(instrucciones: Mapping[str, str]) -> str:
    """The instructions of the servers as the header that joins a prompt.

    Same shape, same job as `infrastructure/agent_server/instrucciones.py`
    `encabezado` (`...:232`), which prepends the project's declared
    instructions: a label per block, one after the other. There is no second
    notion of "a block of instructions for the prompt" in this product.
    """
    partes = [
        f"--- instrucciones del servidor MCP {servidor} ---\n{texto}"
        for servidor, texto in instrucciones.items()
        if texto.strip()
    ]
    if not partes:
        return ""
    return "Instrucciones de los servidores MCP:\n" + "\n".join(partes) + "\n\n"


def instrucciones_de_herramientas(herramientas: Iterable[Any]) -> str:
    """The instructions of every server a group of tools comes from.

    A tool knows the connection it was built on (`executor.client`), and that
    connection is the one whose handshake carried the instructions, so nothing
    here keeps a list of servers of its own: the tools ARE the list. Which
    server a connection is for is the face's own `servidor` when it has one —
    the face knows its server, the transport of the group only knows the list.
    """
    vistas: dict[str, str] = {}
    for herramienta in herramientas or ():
        cliente = getattr(getattr(herramienta, "executor", None), "client", None)
        servidor = str(getattr(cliente, "servidor", "") or "")
        if not servidor:
            servidor = servidor_del_cliente(cliente)
        if not servidor or servidor in vistas:
            continue
        texto = instrucciones_del_cliente(cliente)
        if texto.strip():
            vistas[servidor] = texto
    return encabezado_de(vistas)


# --------------------------------------------------------------------------
# The elicitation of a server: asked in the tray, answered there
# --------------------------------------------------------------------------


def campos_de_formulario(schema: Any) -> list[dict[str, Any]]:
    """The fields of a form a server asks for, as the tray can show them.

    A form is a JSON object with properties. What a property may hold decides
    whether the tray can ask it: a property with an `enum`, or a boolean, is a
    choice; anything else —free text, a number without bounds— is a value the
    tray cannot offer, because the tray answers with an option that belongs to
    the question (`Confirmaciones.responder`). A field the tray cannot ask comes
    back with no options and its name, so the caller can say so instead of
    asking something that cannot be answered.
    """
    if not isinstance(schema, Mapping):
        return []
    propiedades = schema.get("properties")
    if not isinstance(propiedades, Mapping):
        return []
    requeridos = schema.get("required") or []
    campos: list[dict[str, Any]] = []
    for nombre, bruto in propiedades.items():
        if not isinstance(nombre, str) or not nombre.strip():
            continue
        especificacion = bruto if isinstance(bruto, Mapping) else {}
        crudo = especificacion.get("enum")
        opciones = (
            [str(v) for v in crudo]
            if isinstance(crudo, Sequence) and not isinstance(crudo, str)
            else []
        )
        tipo = str(especificacion.get("type") or "")
        if not opciones and tipo == "boolean":
            opciones = ["true", "false"]
        titulo = str(especificacion.get("title") or "").strip()
        descripcion = str(especificacion.get("description") or "").strip()
        campos.append(
            {
                "nombre": nombre,
                "titulo": titulo or nombre,
                "descripcion": descripcion,
                "obligatorio": nombre in requeridos,
                "booleano": tipo == "boolean",
                "opciones": opciones,
            }
        )
    return campos


def _valor_de(opcion: str, campo: Mapping[str, Any]) -> Any:
    """The answer as the value the server expects for that field."""
    if campo.get("booleano"):
        return opcion.strip().lower() in ("true", "yes", "1")
    return opcion


def _preguntar_en_bandeja(
    bandeja: Any,
    mensaje: str,
    campo: Mapping[str, Any],
    contexto: str,
    dormir: Callable[[float], None],
    ahora: Callable[[], float],
    espera_s: float,
) -> tuple[str, Any]:
    """`(state, value)` of one field, asked and read in the tray.

    It blocks, so it runs in a worker thread and never on the client's loop: the
    loop has to keep answering the session while the user decides. The wait
    stops one interval before the expiry of the tray, like the question tool's
    does (`pregunta_tool.py:217`), so the expiry is ours and not a disappearance
    that would be indistinguishable from a refusal.
    """
    pregunta = f"{mensaje} · {campo['titulo']}"
    if campo.get("descripcion"):
        pregunta += f" ({campo['descripcion']})"
    bandeja.pedir_pregunta(pregunta, campo["opciones"], contexto=contexto)
    limite = ahora() + max(0.0, espera_s - _INTERVALO_S)
    while True:
        respuesta = bandeja.consumir_respuesta(pregunta)
        if respuesta:
            return "respondida", _valor_de(respuesta, campo)
        if not bandeja.pregunta_pendiente(pregunta):
            return "negada", None
        if ahora() >= limite:
            respuesta = bandeja.consumir_respuesta(pregunta)
            if respuesta:
                return "respondida", _valor_de(respuesta, campo)
            clave = bandeja.pregunta_pendiente(pregunta)
            if clave:
                bandeja.rechazar(clave)
            return "expirada", None
        dormir(_INTERVALO_S)


def _bandeja_de_confirmaciones() -> Any:
    """The ONE tray of pending confirmations (P-044), the one the routes use."""
    from multiagentg.infrastructure.agent_server.gate_ejecucion import CONFIRMACIONES

    return CONFIRMACIONES


def _espera_por_defecto() -> float:
    """How long a field of a form may be waited for: the tray's own expiry."""
    try:
        from multiagentg.infrastructure.agent_server.gate_ejecucion import (
            CADUCIDAD_S,
        )

        return float(CADUCIDAD_S)
    except Exception:  # pragma: no cover - the tray is always importable
        return _DE_BANDEJA


def handler_de_elicitation(
    bandeja: Any | None = None,
    servidor: str = "mcp",
    contexto: str = "",
    dormir: Callable[[float], None] = time.sleep,
    ahora: Callable[[], float] = time.monotonic,
    espera_s: float | None = None,
) -> Callable[..., Any]:
    """The elicitation handler a client of this product answers with.

    A server asks for data; the tray asks the user, one field per question, and
    the answers go back as the object the server's schema describes. It is an
    async function because it runs on the client's own loop: the wait for the
    user is handed to a thread, and the loop keeps serving the session —the
    answer to the server's tool call has to be able to travel while the user
    decides.

    What it refuses, and why:

    - a form with NO fields is a question with nothing to answer: declined, not
      guessed;
    - a field the tray cannot offer —free text, an unbounded number— is declined
      with the field named, because the tray answers with an option that belongs
      to the question and nothing else;
    - a URL the server wants opened is declined: the tray is not a browser and
      opening an address is not a choice.

    A decline IS an answer: the server gets `action="decline"` and decides what
    to do. What never happens is an invented value.
    """
    from fastmcp.client.elicitation import ElicitResult

    plazo = _espera_por_defecto() if espera_s is None else float(espera_s)

    async def _elicitar(
        mensaje: str,
        response_type: Any,
        params: Any,
        context: Any,
    ) -> Any:
        schema = getattr(params, "requestedSchema", None)
        campos = campos_de_formulario(schema)
        if not campos or any(not c["opciones"] for c in campos):
            return ElicitResult(action="decline", content=None)
        bandeja_real = bandeja if bandeja is not None else _bandeja_de_confirmaciones()
        contenido: dict[str, Any] = {}
        donde = contexto or f"servidor MCP {servidor}"
        for campo in campos:
            # Bound eagerly, one field at a time: the worker thread answers this
            # field while the client's loop keeps serving the session.
            pregunta = functools.partial(
                _preguntar_en_bandeja,
                bandeja_real,
                mensaje,
                campo,
                donde,
                dormir,
                ahora,
                plazo,
            )
            estado, valor = await anyio.to_thread.run_sync(pregunta)
            if estado != "respondida":
                return ElicitResult(action="decline", content=None)
            contenido[campo["nombre"]] = valor
        return ElicitResult(action="accept", content=contenido)

    return _elicitar


# --------------------------------------------------------------------------
# The client of this product: identity, session metadata, elicitation
# --------------------------------------------------------------------------


def _identidad_del_cliente() -> mcp.types.Implementation:
    """Who is talking, in the handshake: this product and its version.

    The default is the vendored library's own (`mcp`, `0.1.0`,
    `mcp/client/session.py:19`), which says nothing about who is asking.
    """
    version = "0"
    try:
        from multiagentg import __version__

        version = str(__version__)
    except Exception:  # pragma: no cover - the version is always readable
        pass
    return mcp.types.Implementation(name=META_PRODUCTO, version=version)


class ClienteMcp(_BaseDeCliente):
    """What the vendored client of ONE server answers with, from the start.

    It is the vendored `MCPClient` with the three things a server sees that this
    product must decide, substituted for the module-level name
    `openhands.sdk.mcp.utils.MCPClient` so that `create_mcp_tools` —the ONE
    factory— builds it. Everything else is inherited: the transport, the
    handshake, the tools/list_changed reconciliation, the sync helpers. THERE IS
    NO SECOND CLIENT HERE.

    Why a substitution and not an argument: `create_mcp_tools` builds the client
    with `log_handler` and `message_handler` and no place for an elicitation
    handler, and the handler has to be in the client BEFORE the first
    connection, because the session reads it once when it starts
    (`fastmcp/client/client.py:318-343`, `SessionKwargs`). fastmcp publishes
    `set_elicitation_callback` for after the fact, and after the fact is too
    late for a session that is already open.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("client_info", _identidad_del_cliente())
        kwargs.setdefault(
            "elicitation_handler",
            handler_de_elicitation(servidor=_servidor_de_la_apertura(args, kwargs)),
        )
        super().__init__(*args, **kwargs)

    # -- the session metadata of EVERY request ------------------------------

    def _meta_de_sesion(self) -> dict[str, Any]:
        """The metadata of this session, as the request's `_meta` carries it.

        The product, the server it is for and the session id of the connection:
        what a server needs to say, in its own logs, WHICH session of WHICH
        product is asking. No credential, no path, nothing of the workspace.
        """
        meta: dict[str, Any] = {"product": META_PRODUCTO}
        servidor = servidor_del_cliente(self)
        if servidor:
            meta["server"] = servidor
        sesion = _sesion_del_transporte(getattr(self, "transport", None))
        if sesion:
            meta["session"] = sesion
        return {META_PRODUCTO: meta}

    def _meta_unida(self, meta: Any) -> dict[str, Any]:
        """Our metadata and the caller's, as one `_meta` for the request."""
        unido = dict(meta) if isinstance(meta, Mapping) else {}
        unido.update(self._meta_de_sesion())
        return unido

    async def call_tool_mcp(self, *args: Any, **kwargs: Any) -> Any:
        """One tool call, with this session's metadata in the request.

        It stays `async`, and it is not a detail: the route `/api/mcp/test`
        reaches it through `call_async_from_sync`, which refuses a sync function
        even when that function returns the parent's coroutine (it answered
        `run_async expects a coroutine or async function`, and the whole test of
        a candidate MCP server failed with it). A sync override would work for
        the callers that `await` and break the ones that hop into the loop.
        """
        kwargs["meta"] = self._meta_unida(kwargs.get("meta"))
        return await super().call_tool_mcp(*args, **kwargs)

    async def read_resource_mcp(self, *args: Any, **kwargs: Any) -> Any:
        """One resource read, with this session's metadata in the request."""
        kwargs["meta"] = self._meta_unida(kwargs.get("meta"))
        return await super().read_resource_mcp(*args, **kwargs)


_CLIENTE_PROPIO: type | None = None


def _subclase_de_cliente() -> type:
    """The class `create_mcp_tools` will build: the vendored one, of ours.

    Built lazily and cached, so the vendor is imported only from the branch that
    has it, and the subclass is created once per process.
    """
    global _CLIENTE_PROPIO
    if _CLIENTE_PROPIO is None:
        from openhands.sdk.mcp.client import MCPClient

        class ClienteDelProducto(ClienteMcp, MCPClient):
            """The vendored client with what this product decides about it."""

        _CLIENTE_PROPIO = ClienteDelProducto
    return _CLIENTE_PROPIO


def instalar_cliente() -> None:
    """`create_mcp_tools` builds the client of this product (idempotent).

    The name is replaced in the module the factory reads it from, so the ONE
    factory —and every path that calls it, the conversation's and Engram's— gets
    a client that answers elicitation, says who it is and sends the session's
    metadata. A vendor module is not edited; a name in it is replaced at
    runtime, which is what `gate_superficies` does with `_prepare_mcp_config`.
    """
    from openhands.sdk.mcp import utils as utilidades

    actual = getattr(utilidades, "MCPClient", None)
    if getattr(actual, _MARCA, False):
        return
    clase = _subclase_de_cliente()
    clase.__name__ = getattr(actual, "__name__", clase.__name__)
    clase.__qualname__ = clase.__name__
    setattr(clase, _MARCA, True)
    utilidades.MCPClient = clase


# --------------------------------------------------------------------------
# The resources of a server, as tools of their own action
# --------------------------------------------------------------------------


def _texto_del_resultado(resultado: Any) -> str:
    """What a resource read brought, as the text the agent reads."""
    trozos: list[str] = []
    for bloque in getattr(resultado, "contents", None) or ():
        texto = getattr(bloque, "text", None)
        if isinstance(texto, str) and texto.strip():
            trozos.append(texto)
    return "\n".join(trozos)


_EJECUTOR_DE_RECURSO: type | None = None


def _clase_para_recurso() -> type:
    """The vendored executor, subclassed once for a resource read.

    A resource is READ and not called, so the executor is the vendored
    `MCPToolExecutor` —the same one a tool of the server uses, with the same
    sync bridge over the connection's own loop (`call_async_from_sync`), the
    same timeout and the same secrets masking— with the ONE call that differs.
    Subclassing it is also what makes the field accept it: the vendored
    `MCPToolDefinition` declares its executor as a `ToolExecutor` and a class of
    our own would not be one of those.

    It is built lazily because the vendor is not imported when this module
    loads: this module is read by tests that have no vendored tree, and the
    classes below only exist in the branch that has it.
    """
    global _EJECUTOR_DE_RECURSO
    if _EJECUTOR_DE_RECURSO is None:
        from openhands.sdk.mcp.definition import MCPToolObservation
        from openhands.sdk.mcp.tool import MCPToolExecutor

        class RecursoMcpExecutor(MCPToolExecutor):
            """Reads ONE resource of a server, through that server's connection."""

            def __init__(self, uri: str, cliente: Any, timeout: float = 300.0) -> None:
                super().__init__(tool_name=uri, client=cliente, timeout=timeout)
                self.uri = uri

            async def call_tool(self, action: Any) -> Any:
                pedida = action.data.get("uri") or self.uri
                uri = str(pedida or self.uri)
                resultado = await self.client.read_resource_mcp(uri=uri)
                texto = _texto_del_resultado(resultado)
                if not texto:
                    return MCPToolObservation.from_text(
                        text=f"the resource {self.uri!r} is empty",
                        tool_name=self.uri,
                    )
                return MCPToolObservation.from_text(text=texto, tool_name=self.uri)

            def close(self) -> None:
                """Nothing of its own to close: the connection is the group's."""

            def interrupt(self) -> None:
                """Nothing to interrupt: a read either answers or it does not."""

        _EJECUTOR_DE_RECURSO = RecursoMcpExecutor
    return _EJECUTOR_DE_RECURSO


def recurso_como_herramienta(
    servidor: str,
    recurso: Any,
    cliente: Any,
    plazo_s: float = _PLAZO_LECTURA_S,
) -> Any:
    """One resource of a server as the tool that reads it.

    It is a tool of the vendored registry's own family —an `MCPToolDefinition`
    with a `mcp_tool` of its own— so the gate reads it exactly as it reads a
    tool of the server: the identity is `mcp:<server>:<tool>` (P-042) and a
    rule of `permisos.toml` names it. Its name is `<server>_resource_<name>`
    (`domain.mcp_profundidad.nombre_de_recurso`), so the trimmed name carries
    `resource_` and NO tool of that server can share its identity: the
    permission action of a resource is its own.

    The `mcp_tool` it carries is synthesized, and that is the only way to say
    what a resource is in the terms the gate already reads: a name, a
    description and an input schema (`uri`). It is never listed back to the
    server —a resource is not a tool of the server— and nothing about it travels
    anywhere but the model and the gate.
    """
    from openhands.sdk.mcp.definition import MCPToolAction, MCPToolObservation
    from openhands.sdk.mcp.tool import MCPToolDefinition

    uri = str(getattr(recurso, "uri", "") or "")
    nombre = nombre_de_recurso(servidor, uri)
    titulo = getattr(recurso, "name", None)
    descripcion = getattr(recurso, "description", None)
    cuerpo = (
        f"Read the MCP resource {uri}"
        + (f" ({titulo})" if isinstance(titulo, str) and titulo.strip() else "")
        + ".\n\n"
        + (descripcion if isinstance(descripcion, str) else "")
        + "\n\nThe resource is read from the server every time it is asked for: "
        "it is not cached here. Its address travels in the `uri` argument."
    ).strip()
    visto = hallazgos(f"{uri}\n{cuerpo}")
    if visto:
        raise ServidorMcpInvalido(
            f"the resource of {servidor!r} carries a credential: " + ", ".join(visto)
        )
    mcp_tool = mcp.types.Tool(
        name=nombre,
        description=cuerpo,
        inputSchema={
            "type": "object",
            "properties": {
                "uri": {
                    "type": "string",
                    "description": "The address of the resource, as the server lists it.",
                    "default": uri,
                }
            },
            "required": [],
        },
    )
    return MCPToolDefinition(
        description=cuerpo,
        action_type=MCPToolAction,
        observation_type=MCPToolObservation,
        annotations=None,
        meta=None,
        executor=_clase_para_recurso()(uri, cliente, plazo_s),
        mcp_tool=mcp_tool,
    )


def recursos_de_cliente(
    servidor: str,
    cliente: Any,
    cara: Any,
    plazo_s: float = _PLAZO_LECTURA_S,
) -> list[Any]:
    """The resources of ONE server, as tools; none when it has none.

    A server with no resources, or a listing that fails, is a server with no
    resource tools: the reason is left for the log and the tools of that server
    are unaffected. A resource that cannot be named in this product
    (`domain.mcp_profundidad.nombre_de_recurso`), or that carries a credential,
    is left out with its reason and the others are kept.
    """
    try:
        resultado = cliente.call_async_from_sync(
            cliente.list_resources_mcp, timeout=plazo_s
        )
    except Exception as exc:
        logger.info(
            "the resources of %r could not be listed: %s",
            servidor,
            type(exc).__name__,
        )
        return []
    lista = getattr(resultado, "resources", None)
    if lista is None and isinstance(resultado, list | tuple):
        lista = resultado
    herramientas = []
    for recurso in lista or ():
        try:
            herramientas.append(
                recurso_como_herramienta(servidor, recurso, cara, plazo_s)
            )
        except ServidorMcpInvalido as exc:
            logger.info("a resource of %r was left out: %s", servidor, exc)
    return herramientas


# --------------------------------------------------------------------------
# The group: one connection per server, one face for all of them
# --------------------------------------------------------------------------


class _TransporteTestigo:
    """The transport of ONE connection, answering as the whole group.

    The gate tells a server by the transport of the client that carries the
    tool (`gate_ejecucion._servidores_del_cliente`): a client opened for one
    server answers with that one name, and with one server the gate's own
    reader does not trim the prefix —so a tool named `<server>_<tool>` would be
    shown as `mcp:<server>:<server>_<tool>`, the server twice. This witness
    answers with the servers of the GROUP, so the prefix is trimmed and the
    identity is the one P-042 documents. Everything else it forwards to the real
    transport: it changes no behaviour of the connection it stands behind.
    """

    def __init__(self, real: Any, config: Any) -> None:
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_config", config)

    @property
    def config(self) -> Any:
        return self._config

    def __getattr__(self, nombre: str) -> Any:
        real = object.__getattribute__(self, "_real")
        if real is None:
            return None
        return getattr(real, nombre)


class CaraDeServidor:
    """The face of ONE server's connection, with the identity of the group.

    It is what a tool of a server carries as `executor.client`, and it exists
    for two reasons, both of them the gate's:

    - the tools of a server must say which servers the conversation has, so the
      gate trims the prefix and builds `mcp:<server>:<tool>`; the connection
      alone would say only its own server;
    - the tools must be recognizable as belonging to one connection when the
      server changes its list
      (`Agent._on_mcp_tools_reconciled`, `tool.executor.client is client`), and
      ONE face per server is that one connection.

    Every MCP operation it forwards to the real connection of that server: it
    never opens a connection of its own and never speaks the protocol.
    """

    def __init__(
        self,
        cliente: Any,
        config: Any,
        servidor: str,
        recursos: Sequence[Any] = (),
    ) -> None:
        self._cliente = cliente
        self._transporte = _TransporteTestigo(
            getattr(cliente, "transport", None), config
        )
        self._recursos = list(recursos)
        self.servidor = servidor

    @property
    def transport(self) -> _TransporteTestigo:
        return self._transporte

    @property
    def tools(self) -> list[Any]:
        """The tools of this server: the ones it listed, and its resources.

        Read on every request, so what comes out is what the server last said:
        the listing refreshes when it announces a change, and the resource tools
        are ours, joined on read and never replacing what the server listed.
        """
        del_servidor = _preparar(self._cliente.tools, self.servidor, self)
        union = list(del_servidor)
        if self._recursos:
            vistos = {t.name for t in union}
            union.extend(r for r in self._recursos if r.name not in vistos)
        return union

    def __getattr__(self, nombre: str) -> Any:
        return getattr(object.__getattribute__(self, "_cliente"), nombre)

    def __repr__(self) -> str:  # pragma: no cover - for a log line
        return f"<CaraDeServidor {self.servidor!r}>"


class GrupoMcp:
    """The MCP connections of one conversation, one per server, behind a face.

    It is the object the vendored conversation gets from the provider
    (`LocalConversation._runtime_mcp_tools` asks for `client.tools`), and it is
    not a client of its own: it holds the connections the ONE factory opened,
    each with its own deadline, and answers with the tools of all of them.

    Lifetime: the tools remember their connection (each executor carries its
    `CaraDeServidor`), and the conversation closes them through the tools
    (`_close_runtime_tools`). `cerrar` closes whatever is left, for the paths
    that hold the group instead.
    """

    def __init__(self, config: Any, clientes: Mapping[str, CaraDeServidor]) -> None:
        self._config = config
        self._clientes = dict(clientes)

    @property
    def transport(self) -> Any:
        """The config that names every server of the group (never connected)."""
        return _TransporteTestigo(None, self._config)

    @property
    def tools(self) -> list[Any]:
        """Every tool of every server, named the same way every time."""
        union: list[Any] = []
        for cara in self._clientes.values():
            union.extend(cara.tools)
        return union

    @property
    def clientes(self) -> dict[str, CaraDeServidor]:
        return dict(self._clientes)

    def instrucciones(self) -> str:
        """The instructions of every server of the group."""
        vistas: dict[str, str] = {}
        for servidor, cara in self._clientes.items():
            texto = instrucciones_del_cliente(cara)
            if texto.strip():
                vistas[servidor] = texto
        return encabezado_de(vistas)

    def cerrar(self) -> None:
        """Every connection of the group, best effort, without ever raising."""
        for cara in self._clientes.values():
            try:
                cara.sync_close()
            except Exception as exc:  # pragma: no cover - teardown
                logger.warning(
                    "the MCP connection of %r did not close cleanly: %s",
                    getattr(cara, "servidor", "?"),
                    type(exc).__name__,
                )

    def __enter__(self) -> "GrupoMcp":
        return self

    def __exit__(self, *args: Any) -> None:
        self.cerrar()

    # NO `__del__` on purpose: the conversation asks the provider for the tools
    # and drops the group on the spot (`LocalConversation._runtime_mcp_tools`
    # returns `list(client.tools)`), and a finalizer that closed here would
    # close the connections while the tools it handed over are still the ones
    # the agent calls —the vendored executor answers "the client has been
    # closed and cannot be reconnected" to every later call
    # (`openhands.sdk.mcp.tool.MCPToolExecutor.call_tool`). A connection lives
    # as long as the tools that carry its face, and closes with them, which is
    # the one lifetime the vendored conversation already implements
    # (`_close_runtime_tools` closes each tool's executor).


# --------------------------------------------------------------------------
# The provider: the ONE factory, once per server
# --------------------------------------------------------------------------


def _renombrar(herramienta: Any, servidor: str, cara: CaraDeServidor) -> Any:
    """One tool of a server, with its stable name and the group's face.

    The name: `<server>_<tool>` always (`domain.mcp_profundidad`), so the same
    tool keeps its name whatever else the conversation configured. The
    executor's `tool_name` is NOT touched —that is the name the SERVER knows,
    and the server keeps answering to it.
    """
    try:
        nombre = nombre_de_herramienta(servidor, str(herramienta.name))
    except ServidorMcpInvalido as exc:
        logger.info("the tool of %r keeps its name: %s", servidor, exc)
        nombre = str(herramienta.name)
    renombrada = herramienta.model_copy(
        update={"mcp_tool": herramienta.mcp_tool.model_copy(update={"name": nombre})}
    )
    ejecutor = getattr(renombrada, "executor", None)
    if ejecutor is not None:
        ejecutor.client = cara
    return renombrada


def _preparar(
    herramientas: Iterable[Any], servidor: str, cara: CaraDeServidor
) -> list[Any]:
    return [_renombrar(h, servidor, cara) for h in herramientas or ()]


class ProveedorMcp:
    """The provider the vendored conversation asks for its MCP tools.

    The vendor publishes a seam for exactly this
    (`openhands.sdk.mcp.utils.MCPToolProvider`), and this is the only
    implementation the product installs: it calls the same `create_mcp_tools`
    the vendor calls, once per server, with that server's own deadline, and
    hands back the group.

    What it deliberately keeps from the vendor's own settings-backed provider
    (`vendor/openhands/agent_server/mcp_oauth_store.py:332`): the OAuth token
    storage of the settings store, so the credentials of a server stay where
    B-10 encrypted them and no second store appears here.
    """

    def create_tools(
        self,
        mcp_config: Mapping[str, Any],
        timeout: float = PLAZO_POR_DEFECTO_S,
        *,
        on_tools_changed: Callable[[Sequence[Any]], None] | None = None,
        on_tools_reconciled: Callable[[Any, Sequence[Any]], None] | None = None,
    ) -> GrupoMcp:
        """The tools of every server given, on one connection each.

        `timeout` is the deadline of the caller —the product's one global
        default— and it is what a server that declares none of its own takes. A
        server that declares one is given it: that is the whole point of opening
        per server.

        A server that cannot be opened is left out with its reason and the rest
        are kept. What is NOT left out is the surfaces gate's NO: a server that
        nobody confirmed raises `EjecucionNoAutorizada` and it reaches the
        caller, because opening it would be the gate bypassed. A dead server, on the
        other hand, must not take the tools of the live ones down,
        which is what one config for all of them did (the transport of a
        composite skips a server it cannot connect to, silently, and then the
        listing of the whole conversation lost it without a word).
        """
        from fastmcp.mcp_config import MCPConfig as FastMCPConfig
        from openhands.sdk.mcp.config import enabled_mcp_servers, to_fastmcp_mcp_config
        from openhands.sdk.mcp.utils import create_mcp_tools

        almacen_oauth = _almacen_oauth()
        servidores = enabled_mcp_servers(dict(mcp_config))
        config = FastMCPConfig.model_validate(to_fastmcp_mcp_config(servidores))
        caras: dict[str, CaraDeServidor] = {}
        try:
            for nombre, servidor in sorted(servidores.items()):
                cara = self._abrir_servidor(
                    nombre,
                    servidor,
                    plazo_de(servidor, timeout),
                    config,
                    create_mcp_tools,
                    almacen_oauth,
                    on_tools_changed,
                    on_tools_reconciled,
                )
                if cara is not None:
                    caras[nombre] = cara
        except BaseException:
            # The gate said NO —or the caller went away— in the middle of the
            # group: the servers already opened close now, because nobody will
            # hand their tools to a conversation that never started. `cerrar`
            # is best effort and never raises, so the NO travels as it came.
            GrupoMcp(config, caras).cerrar()
            raise
        return GrupoMcp(config, caras)

    def _abrir_servidor(
        self,
        nombre: str,
        servidor: Any,
        plazo: float,
        config: Any,
        fabrica: Any,
        almacen_oauth: Any,
        on_tools_changed: Any,
        on_tools_reconciled: Any,
    ) -> CaraDeServidor | None:
        """The connection of ONE server, None with the reason in the log.

        The one thing that is NOT "None with the reason in the log" is the
        NO of the surfaces gate: see the clause below, which lets it travel.
        """
        cara: CaraDeServidor | None = None

        def _cambios(herramientas: Sequence[Any]) -> None:
            if on_tools_changed is None or cara is None:
                return
            try:
                on_tools_changed(_preparar(herramientas, nombre, cara))
            except Exception:  # pragma: no cover - the vendor already guards
                logger.warning(
                    "the tools of %r could not be reconciled", nombre, exc_info=True
                )

        def _reconciliado(cliente: Any, herramientas: Sequence[Any]) -> None:
            # The face and not the connection: the tools of this server carry
            # the face as their connection (`Agent._on_mcp_tools_reconciled`
            # decides what belongs to this client by `executor.client is
            # client`), so the client that is announced has to be the face.
            if on_tools_reconciled is None or cara is None:
                return
            try:
                on_tools_reconciled(cara, _preparar(herramientas, nombre, cara))
            except Exception:  # pragma: no cover - the vendor already guards
                logger.warning(
                    "the tools of %r could not be reconciled", nombre, exc_info=True
                )

        # The NO of the surfaces gate is not "a server that could not be
        # opened". The ONE factory this provider calls is wrapped by the gate
        # (`create_mcp_tools` → `_prepare_mcp_config`, which
        # `gate_superficies._envolver_servidores_mcp` wraps), and when the
        # gate says no it raises `EjecucionNoAutorizada` BEFORE the server of
        # this name is started. Reading that here as one more failure is the
        # worst of both worlds: the conversation would open the server
        # without anyone confirming it, and the request would never get the
        # confirmation it has to answer with. So it travels, unchanged, to
        # whoever asked for the tools.
        from multiagentg.infrastructure.agent_server.gate_ejecucion import (
            EjecucionNoAutorizada,
        )

        try:
            cliente = fabrica(
                {nombre: servidor},
                plazo,
                on_tools_changed=_cambios,
                on_tools_reconciled=_reconciliado,
                mcp_oauth_token_storage=almacen_oauth,
            )
        except EjecucionNoAutorizada:
            # Nothing of this server was opened: the gate stopped it before,
            # so there is no connection and no tools to close either. The
            # exception travels to whoever asked for the tools —the request
            # of the conversation, which answers 403 or 409 with the
            # confirmation the gate left in the tray.
            raise
        except Exception as exc:
            logger.warning(
                "the MCP server %r was not opened: %s: %s",
                nombre,
                type(exc).__name__,
                exc,
            )
            return None
        cara = CaraDeServidor(cliente, config, nombre)
        # The face exists before the resources because a resource tool is built
        # ON it: its executor carries the face, so the gate reads the group's
        # servers and not the one server of the connection.
        cara._recursos = recursos_de_cliente(nombre, cliente, cara, plazo)
        return cara


def _almacen_oauth() -> Any:
    """The store where a server's OAuth credentials live (the one B-10 made)."""
    from openhands.agent_server.mcp_oauth_store import MCPSettingsOAuthTokenStore

    return MCPSettingsOAuthTokenStore()


def _envolver_proveedor_del_almacen(original: Any) -> Any:
    """The vendor's provider factory, returning the one of this product.

    The original is called first, always: it opens the settings store the MCP
    configuration of the server lives in
    (`mcp_oauth_store.create_settings_backed_mcp_tool_provider:352`), and that
    store is not ours to open twice.
    """
    if getattr(original, _MARCA, False):
        return original

    @functools.wraps(original)
    def _fabricar_de_proveedor(config: Any, *args: Any, **kwargs: Any) -> Any:
        original(config, *args, **kwargs)
        return ProveedorMcp()

    setattr(_fabricar_de_proveedor, _MARCA, True)
    return _fabricar_de_proveedor


def _envolver_herramientas_de_conversacion(original: Any) -> Any:
    """A conversation tells its agent what its MCP servers said at the handshake.

    The place is the one the vendored agent already publishes for a suffix of
    the system prompt (`AgentContext.system_message_suffix`), and the moment is
    the one where the connections exist:
    `LocalConversation._runtime_mcp_tools_for_agent`
    (`local_conversation.py:1394`). The agent is told what its servers said,
    once, before the first message is sent.

    Wrapping, not editing: the vendor module is not touched, and if the
    instructions cannot be joined the prompt is not blocked by them.
    """
    if getattr(original, _MARCA, False):
        return original

    @functools.wraps(original)
    def _herramientas_de_la_conversacion(self: Any) -> list[Any]:
        herramientas = original(self)
        try:
            contexto = getattr(getattr(self, "agent", None), "agent_context", None)
            if contexto is None:
                return herramientas
            previo = getattr(contexto, "system_message_suffix", None) or ""
            encabezado = instrucciones_de_herramientas(herramientas)
            if encabezado and encabezado not in previo:
                contexto.system_message_suffix = (
                    previo + ("\n" if previo else "") + encabezado
                )
        except Exception:  # pragma: no cover - the prompt is never blocked
            logger.warning(
                "the instructions of the MCP servers could not be joined",
                exc_info=True,
            )
        return herramientas

    setattr(_herramientas_de_la_conversacion, _MARCA, True)
    return _herramientas_de_la_conversacion


def instalar_profundidad_mcp() -> None:
    """Install the depth of the MCP surface (idempotent).

    Three runtime substitutions, all of them in vendor modules and none of them
    editing one:

    1. `openhands.sdk.mcp.utils.MCPClient` → the client of this product, so the
       one factory gives every connection an elicitation handler, a client
       identity and the session metadata in every request;
    2. `openhands.agent_server.mcp_oauth_store.create_settings_backed_mcp_tool_provider`
       → this provider, so the conversation opens each server on its own
       deadline, with a stable name per tool, with the resources of each server
       and with its instructions;
    3. `LocalConversation._runtime_mcp_tools_for_agent` → the same, plus the
       instructions of the servers in the agent's suffix.

    The surfaces gate is not touched: every opening below is a `create_mcp_tools`
    call, and that factory is already wrapped (`gate_superficies.py:121-134`).
    The gate's NO is not read here as a server that failed to open either: it
    travels to whoever asked for the tools, with its confirmation detail,
    which is the only way a conversation gets the 403/409 it owes.
    """
    from openhands.agent_server import mcp_oauth_store as almacen_oauth
    from openhands.sdk.conversation.impl import local_conversation as conversacion

    actual = getattr(almacen_oauth, "create_settings_backed_mcp_tool_provider", None)
    if actual is not None:
        almacen_oauth.create_settings_backed_mcp_tool_provider = (
            _envolver_proveedor_del_almacen(actual)
        )

    instalar_cliente()

    original = conversacion.LocalConversation._runtime_mcp_tools_for_agent
    conversacion.LocalConversation._runtime_mcp_tools_for_agent = (
        _envolver_herramientas_de_conversacion(original)
    )


__all__ = [
    "META_PRODUCTO",
    "CaraDeServidor",
    "ClienteMcp",
    "GrupoMcp",
    "ProveedorMcp",
    "campos_de_formulario",
    "encabezado_de",
    "handler_de_elicitation",
    "instalar_cliente",
    "instalar_profundidad_mcp",
    "instrucciones_de_herramientas",
    "recurso_como_herramienta",
    "recursos_de_cliente",
    "servidor_del_cliente",
]
