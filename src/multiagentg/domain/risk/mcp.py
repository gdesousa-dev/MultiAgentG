"""The name of an MCP tool: `mcp:<server>:<tool>` (P-042).

The owner decided on 2026-11-07 (`docs/specs/006-workflow-adoption/
OWNER-DECISIONS-2026-11-07.md`, row P-042) that an MCP tool is called
`mcp:<server>:<tool>`, and that this is the name used in `permisos.toml`, in the
execution gate, in the UI and in the audit. The general rule behind it —one
source of truth per functionality— is why the name is built HERE and nowhere
else: a module that joins the colons by hand, or that trims the server prefix on
its own, is a second place where the format can break without anybody noticing.
The gate calls `nombre_mcp`, and what the gate shows when it denies or asks for
confirmation on an MCP tool is that same string.

A name that does not fit the format is not built halfway: the colons separate the
server from the tool, so a server or a tool carrying them makes the name
ambiguous (`mcp:a:b:x`: server `a` with tool `b:x`, or server `a:b` with tool
`x`?), and then no rule in `permisos.toml` could say what it refers to.
`NombreMcpInvalido` says so in full instead of letting a silently broken name
through.

No side effects: these are plain strings.
"""

from collections.abc import Sequence

#: The prefix that makes an MCP identity recognizable in `permisos.toml`.
PREFIJO_MCP = "mcp"
#: The separator between the prefix, the server and the tool.
SEPARADOR_MCP = ":"
#: Slashes: a name carrying them is not a name in this format either.
_BARRAS = ("/", "\\")


class NombreMcpInvalido(ValueError):
    """The server or the tool cannot be named in this format."""


def _parte(valor: object, que: str) -> str:
    """The part of the name, or `NombreMcpInvalido` if it cannot be one.

    `que` arrives with its article ("el servidor", "la herramienta") because the
    error has to say which part it is talking about.
    """
    if not isinstance(valor, str) or not valor.strip():
        raise NombreMcpInvalido(
            f"the MCP name cannot be built: {que} cannot be empty ({valor!r})"
        )
    if valor != valor.strip():
        raise NombreMcpInvalido(
            f"the MCP name cannot be built: {que} {valor!r} has spaces at its "
            "edges, and the name would not be the one written in the rule"
        )
    if SEPARADOR_MCP in valor:
        raise NombreMcpInvalido(
            f"the MCP name cannot be built: {que} {valor!r} carries the "
            f"separator {SEPARADOR_MCP!r}, and the name would be ambiguous"
        )
    if any(barra in valor for barra in _BARRAS):
        raise NombreMcpInvalido(
            f"the MCP name cannot be built: {que} {valor!r} carries a slash, "
            "which is not a name in this format"
        )
    return valor


def nombre_mcp(servidor: str, herramienta: str) -> str:
    """`mcp:<server>:<tool>`, the identity of an MCP tool.

    It is the name with which a rule of `permisos.toml` names the tool and the
    one the gate shows when it denies it or asks for confirmation on it.
    Neither an empty server nor an empty tool is accepted, nor one with spaces
    at its edges, with the separator or with slashes (`NombreMcpInvalido`): a
    broken name is not detected when it is read, it is detected when it is
    built.
    """
    return SEPARADOR_MCP.join(
        (
            PREFIJO_MCP,
            _parte(servidor, "el servidor"),
            _parte(herramienta, "la herramienta"),
        )
    )


def servidor_y_herramienta(
    nombre: str, servidores: Sequence[str]
) -> tuple[str, str] | None:
    """The `(server, tool)` behind a listed name, or None.

    The vendor opens a SINGLE MCP client for every server of the conversation
    (`openhands.sdk.mcp.utils.create_mcp_tools`), and how each tool is listed
    depends on how many servers there are —measured against the real vendor and
    fastmcp 3.4.10:

    - with ONE server, the tools are listed under their own name (`alpha`): the
      transport delegates directly to the single server;
    - with SEVERAL, each one is listed as `<server>_<tool>` (`uno_alpha`):
      fastmcp mounts each server with its name as namespace (`Namespace`,
      `fastmcp/server/transforms/namespace.py`).

    That is why the prefix is only trimmed when there is more than one server:
    with a single one, the tool `fs_read` of a server `fs` is `fs_read`, not
    `read`. And if the name does not carry the prefix of any server, or carries
    the prefix of more than one (servers `a` and `a_b`), there is no telling
    whose it is: None is returned, and without a server there is no identity
    for a rule to name.
    """
    if not nombre:
        return None
    nombres = [str(servidor) for servidor in servidores]
    if len(nombres) == 1:
        return nombres[0], nombre
    candidatos = [
        servidor
        for servidor in dict.fromkeys(nombres)
        if nombre.startswith(servidor + "_")
    ]
    if len(candidatos) != 1:
        return None
    servidor = candidatos[0]
    return servidor, nombre[len(servidor) + 1 :]


def otro_nombre_mcp(identidad: str, listado: str) -> str | None:
    """The other identity of a tool listed as `<server>_<tool>`, or None.

    The product names every tool that way. The identity trims the prefix only
    with several servers, so both `mcp:<server>:<tool>` and
    `mcp:<server>:<server>_<tool>` are in use, and a rule may say either.
    """
    servidor = identidad.split(SEPARADOR_MCP)[1]
    prefijo = f"{servidor}_"
    if not listado.startswith(prefijo):
        return None
    largo = nombre_mcp(servidor, listado)
    if identidad != largo:
        return largo
    return nombre_mcp(servidor, listado[len(prefijo) :])
