"""What an MCP server declares, read as the numbers and names it declares (B-11).

The vendored tree holds ONE MCP server per entry of the settings store
(`openhands.sdk.mcp.config.MCPServer`), and each entry may declare its own
deadline and its own transport. Nothing read either of them: the conversation
passes a single `timeout` to `create_mcp_tools` for every server it opens
(`vendor/openhands/sdk/conversation/impl/local_conversation.py:124` and `:1383`,
`_RUNTIME_MCP_TIMEOUT_SECS = 30`) and the transport of a remote server is
whatever the caller happened to write, so a slow server parks the slowest
server's deadline and a fast one is waited on as long as the slowest.

This module is the reading of those declarations, and nothing else: plain
values in, plain values out, no processes, no network, no clock. What each
value MEANS is decided here once:

- the deadline of a server is its own `timeout`, in MILLISECONDS —that is the
  unit of that field in the canonical MCP configuration the vendored model
  mirrors field for field (`fastmcp.mcp_config.StdioMCPServer.timeout`,
  `RemoteMCPServer.timeout`, both "Maximum response time in milliseconds"),
  and the `sse_read_timeout` in SECONDS, which is what fastmcp's transports
  take. A server that declares neither one takes the deadline of the caller,
  which is the product's one global default;
- the transport of a server is the one it declares, or nothing at all when it
  declares none: `MCPServer.transport` accepts `None` and the vendored
  normalization hands it to fastmcp, which then reads the address and decides
  (`fastmcp.mcp_config.infer_transport_type_from_url`). Declaring none is
  therefore a real choice —let the adapter negotiate— and not a missing value;
- the name of a tool of a server is `<server>_<tool>`, ALWAYS, whether the
  conversation has one server or nine. The vendor's client lists a single
  server's tools under their own name and namespaces them as `<server>_<tool>`
  when there are several
  (`fastmcp/client/transports/config.py:39`), so the name a model sees —and
  the one a rule of `permisos.toml` names— changed with the number of servers
  configured. Read from the same server, always the same name.

No side effects: these are the values a server declared, read the same way
everywhere they are read.
"""

import re
from typing import Any

#: The deadline a server takes when it declares none. It is the one the
#: vendored conversation uses for every server (`_RUNTIME_MCP_TIMEOUT_SECS`),
#: so a store without declarations behaves exactly as it did before.
PLAZO_POR_DEFECTO_S = 30.0

#: The shortest deadline a declaration may resolve to. A server that declares a
#: deadline of 0 ms declares a deadline nobody can meet, and the connection is
#: dropped before it can answer anything: the floor is the smallest value that
#: still lets a local server answer.
PLAZO_MINIMO_S = 0.05

#: The longest. A server that declares a deadline of a day would hold a
#: conversation's turn for a day.
PLAZO_MAXIMO_S = 600.0

#: How much of a server's instructions may reach the prompt. The instructions
#: of a server are guidance for the model, not a document, and one server
#: cannot displace the rest of the prompt.
MAX_INSTRUCCIONES = 8 * 1024

#: The characters a name in this product may not carry. A tool name is a name
#: the model types and a rule names: the colons would break the `mcp:<server>:
#: <tool>` identity (`domain.risk.mcp`) and the slashes are not a name here.
_PROHIBIDOS = ("/", "\\", ":", "\n", "\r", "\t")

#: What replaces a run of anything that is not a name character.
_NO_NOMBRE = re.compile(r"[^0-9A-Za-z_.-]+")

#: The transport that says "the adapter decides". It is not a value the
#: vendored `MCPServer` accepts, so it is resolved HERE, into no transport at
#: all, before the server reaches the store or the client.
TRANSPORTE_AUTO = "auto"


class ServidorMcpInvalido(ValueError):
    """What a server declares cannot be read as what it declares to be."""


def _plazo_declarado(servidor: Any) -> float | None:
    """The deadline the server itself declares, in seconds, or None.

    `timeout` is milliseconds (the canonical MCP configuration's unit, the one
    the vendored `MCPServer` mirrors field for field) and `sse_read_timeout` is
    seconds (fastmcp's own transports take seconds), so the one figure the
    caller gets back is in seconds whichever one the server used. A server that
    declares both is resolved by the one that CUTS FIRST: the most demanding
    deadline is the smallest one, and that is the one that protects the turn.
    """
    encontrados: list[float] = []
    bruto = getattr(servidor, "timeout", None)
    if isinstance(bruto, int | float) and not isinstance(bruto, bool):
        encontrados.append(float(bruto) / 1000.0)
    bruto = getattr(servidor, "sse_read_timeout", None)
    if isinstance(bruto, int | float) and not isinstance(bruto, bool):
        encontrados.append(float(bruto))
    if not encontrados:
        return None
    return min(encontrados)


def plazo_de(servidor: Any, por_defecto: float = PLAZO_POR_DEFECTO_S) -> float:
    """The deadline of this server in seconds, bounded to something sane.

    A server that declares its own deadline is given it; one that declares none
    takes the caller's, which is the product's one global default. Whatever the
    source, the answer is bounded by `PLAZO_MINIMO_S` and `PLAZO_MAXIMO_S`: a
    declaration is a number a person wrote, and a number outside those bounds is
    not a deadline but a way to hang a turn or to drop a healthy server.
    """
    declarado = _plazo_declarado(servidor)
    valor = float(por_defecto) if declarado is None else declarado
    if valor != valor:  # NaN: not a deadline either.
        return PLAZO_POR_DEFECTO_S
    return min(max(valor, PLAZO_MINIMO_S), PLAZO_MAXIMO_S)


def transporte_de(servidor: Any) -> str:
    """The transport of this server: the declared one, or "" when it is auto.

    `auto` —the value a person writes when the adapter should decide— resolves
    to NO transport here, and that is what the vendored model accepts
    (`MCPServer.transport` is optional): from there the vendored normalization
    hands the address to fastmcp, which reads it and decides between streamable
    HTTP and SSE. A server with a command is local and its transport stays
    `stdio` whatever was written, because a command is not an address.
    """
    if str(getattr(servidor, "command", "") or "").strip():
        return "stdio"
    declarado = getattr(servidor, "transport", None)
    if declarado is None:
        return ""
    texto = str(declarado).strip().lower()
    if not texto or texto == TRANSPORTE_AUTO:
        return ""
    return texto


def _parte(texto: str, que: str) -> str:
    """One part of a name, or `ServidorMcpInvalido` saying which one it is."""
    limpio = texto.strip()
    if not limpio:
        raise ServidorMcpInvalido(f"{que} cannot be empty")
    if any(marca in limpio for marca in _PROHIBIDOS):
        raise ServidorMcpInvalido(
            f"{que} {texto!r} carries a character that is not a name here "
            f"({', '.join(repr(m) for m in _PROHIBIDOS)})"
        )
    return limpio


def nombre_de_herramienta(servidor: str, herramienta: str) -> str:
    """`<server>_<tool>`: the one name of a tool of a server, always.

    The prefix is always there, so the same tool of the same server is called
    the same whether the conversation configured one MCP server or nine. The
    vendor's client namespaces only when it mounts several servers
    (`fastmcp/client/transports/config.py:39`), so without this the name —and
    every rule naming it— moved with the number of servers.
    """
    return f"{_parte(servidor, 'the server')}_{_parte(herramienta, 'the tool')}"


def nombre_de_recurso(servidor: str, recurso: str) -> str:
    """`<server>_resource_<name>`: the one name of a resource of a server.

    A resource is a thing the server holds and the model reads, not a tool the
    server runs, so its name says so: two different names for two different
    permission actions. The `<name>` comes from the address of the resource and
    not from the server's own label for it, because the address is what
    identifies it —two resources may share a label— and a URI's own characters
    are not a name here.
    """
    return f"{_parte(servidor, 'the server')}_resource_{slug_de_uri(recurso)}"


def slug_de_uri(uri: str) -> str:
    """The name of an address: what it points at, as a name.

    `info://docs/readme` is `docs-readme`. The whole path is kept and not only
    its last step, so two addresses that point at things called the same in two
    places do not become the same name. What an address ASKS for —its query and
    its fragment— is not what it points at, so it is dropped. Anything that is
    left after that —empty, or only separators— is an address with nothing to
    name, and `ServidorMcpInvalido` says so instead of inventing a name that
    would collide with the next one.
    """
    texto = str(uri or "").strip()
    if not texto:
        raise ServidorMcpInvalido("the resource has no address")
    if "://" in texto:
        cuerpo = texto.split("://", 1)[1]
    elif ":" in texto:
        cuerpo = texto.split(":", 1)[1]
    else:
        cuerpo = texto
    cuerpo = cuerpo.split("#", 1)[0].split("?", 1)[0]
    trozos = [t.strip() for t in re.split(r"[/\\]+", cuerpo) if t.strip()]
    if not trozos:
        raise ServidorMcpInvalido(f"the address {uri!r} has nothing to name")
    nombre = _NO_NOMBRE.sub("-", "-".join(trozos)).strip("-._")
    if not nombre:
        raise ServidorMcpInvalido(f"the address {uri!r} has nothing to name")
    return nombre[:80]


def instrucciones_limpias(texto: str | None, maximo: int = MAX_INSTRUCCIONES) -> str:
    """A server's instructions, ready to be read by a model.

    Nothing is rendered or rewritten: they are the instructions the server sent
    at the handshake, cut at `maximo` characters so one server cannot displace
    the rest of the prompt, and without the leading and trailing blank lines
    they came with. Empty text stays empty: a server with nothing to say adds
    nothing, and the handshake's own `instructions` is optional, so a server
    that says nothing arrives as `None`.
    """
    if not isinstance(texto, str):
        return ""
    recortado = texto.strip()
    if not recortado:
        return ""
    if len(recortado) > maximo:
        return recortado[:maximo].rstrip() + "\n[… the instructions were cut here]"
    return recortado
