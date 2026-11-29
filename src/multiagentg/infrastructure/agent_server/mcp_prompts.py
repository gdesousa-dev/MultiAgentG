"""The prompts of an MCP server, surfaced as commands of the product (B-30).

Nothing read them. An MCP server may expose prompts —a named template with
arguments, which is exactly what a command is (`docs/commands`: templates with
model/agent/subagent, and MCP prompts are commands)— and the product only took its
tools: `vendor/openhands/sdk/mcp/utils.py` lists tools and nothing else, and
`gate_ejecucion` turns those into actions with the identity `mcp:<server>:<tool>`.
So a prompt a server ships was invisible.

This is the reader, and it reuses what already exists instead of building a second
channel:

- the transport is the ONE the vendored SDK configures for that server:
  `openhands.sdk.mcp.config.to_fastmcp_mcp_config` (`:739`) builds the
  `{"mcpServers": …}` config, and `openhands.sdk.mcp.client.MCPClient` is the
  fastmcp client that speaks it. No second connection factory, no second protocol;
- what a prompt IS, once it is here, is `domain.comando_def.Comando` —the same
  type a file command and a plugin command are— so a prompt has a name, a body, a
  source (`mcp`) and the model/agent/subagent a command may declare. There is no
  second notion of command;
- the naming of a prompt is the command's own: `domain.comando_def.nombre_valido`,
  the same shape a file command and a plugin command are named by, so a menu that
  is called by name answers one thing. A prompt whose name is not one carries its
  reason and does not stop the rest.

What it does NOT do:

- it does not read a server that is not declared. The servers are the ones the
  product's MCP configuration already holds (`infrastructure/mcp/configuracion.py`),
  and a server that is off (`enabled` false) or without a transport is not read;
- it does not carry a credential into the command: the reasoning of a prompt is a
  text like any other, and `domain.secretos` is the rule (P-121), so a prompt whose
  description or argument carries a key is refused with the kinds that were seen;
- it does not FETCH the rendered prompt. Rendering one is a call with the
  conversation's arguments and it happens when the command runs, not when the menu
  is built: here only what the server DECLARES is surfaced.

Layer: infrastructure. It talks to processes and to the network through the client
the vendored SDK already builds, so it lives here.
"""

import asyncio
from dataclasses import replace
from typing import Any

from multiagentg.domain.comando_def import MCP, Comando
from multiagentg.domain.comando_def import comando as comando_nuevo
from multiagentg.domain.comando_def import deducir as nombre_sin_colision
from multiagentg.domain.secretos import hallazgos

#: How long one server may take to say what prompts it has. A server that is down
#: must not park the start of a conversation. A local server is a child process
#: that boots Python and imports the MCP stack: that took more than twenty
#: seconds on a loaded machine, and the read then answered with no prompts at
#: all instead of the menu. Sixty is the ceiling a slow start does not turn into
#: a silent "this server has nothing".
TIMEOUT_S = 60.0


class PromptsMcpError(ValueError):
    """Why the prompts of a server cannot be read."""


def _argumento(nombre: Any) -> str:
    """One argument name, or '' when the prompt does not name it."""
    if isinstance(nombre, str):
        return nombre.strip()
    return str(getattr(nombre, "name", "") or "").strip()


def prompt_como_comando(prompt: Any, servidor: str) -> Comando:
    """One prompt of a server as the command it is.

    The name of the command is the command's own —the name a caller types— the
    body is the prompt's own description (what it says it does: the prompt is
    RENDERED by the server when it runs, not assembled here) and the arguments
    become the placeholders the body names. Which server it came from is remembered
    in `servidor`, so a menu can say where a command is without a second identifier.
    """
    etiqueta = getattr(prompt, "name", None)
    if not isinstance(etiqueta, str) or not etiqueta.strip():
        raise PromptsMcpError("a prompt of the server has no name")
    argumentos = tuple(
        a
        for a in (_argumento(arg) for arg in (getattr(prompt, "arguments", None) or ()))
        if a
    )
    descripcion = getattr(prompt, "description", None)
    cuerpo = descripcion if isinstance(descripcion, str) else ""
    visto = hallazgos(f"{etiqueta}\n{cuerpo}")
    if visto:
        raise PromptsMcpError(
            f"the prompt of {servidor!r} carries a credential: " + ", ".join(visto)
        )
    return comando_nuevo(
        nombre=etiqueta,
        origen=MCP,
        cuerpo=cuerpo,
        descripcion=cuerpo,
        servidor=servidor,
        argumentos=argumentos,
    )


def comandos_de_prompts(prompts: Any, servidor: str) -> tuple[Comando, ...]:
    """The prompts a server answers, as commands, each with the server it came from.

    A prompt that cannot be a command —no name, a name that is not a command name, a
    credential— carries its reason and does not stop the rest: one bad prompt of a
    server is that server's problem, and the menu keeps the ones that are commands.
    """
    if not isinstance(prompts, list | tuple):
        raise PromptsMcpError("the list of prompts of a server is not a list")
    comandos: list[Comando] = []
    for prompt in prompts:
        try:
            comandos.append(prompt_como_comando(prompt, servidor))
        except PromptsMcpError, ValueError:
            continue
    return tuple(comandos)


def _config_del_servidor(servidor: Any, nombre: str) -> dict | None:
    """The fastmcp config of ONE server, or None when it cannot be read.

    It goes through `to_fastmcp_mcp_config` —the boundary the vendored SDK
    publishes so a secret never leaks into a connection config— so the transport,
    the auth and the arguments are the vendor's, not a copy.
    """
    if getattr(servidor, "enabled", True) is False:
        return None
    if (
        getattr(servidor, "command", None) is None
        and getattr(servidor, "url", None) is None
    ):
        return None
    try:
        from openhands.sdk.mcp.config import to_fastmcp_mcp_config

        return to_fastmcp_mcp_config({nombre: servidor})
    except Exception:
        return None


async def _prompts_de(servidor: Any, nombre: str) -> list:
    """The prompts one server exposes, or [] when it cannot be read."""
    config = _config_del_servidor(servidor, nombre)
    if config is None:
        return []
    from fastmcp import Client

    async with Client(config) as cliente:
        return list(await cliente.list_prompts())


def leer_prompts(servidor: Any, nombre: str = "mcp") -> tuple[Comando, ...]:
    """The prompts of ONE server as commands, read through the vendored client.

    A server that does not answer, or that is not declared, is no prompts: the
    reason stays with the caller, and the menu is built with what the other servers
    do answer. This function is synchronous because its caller is: the prompts are
    read once, when the menu is built.
    """
    try:
        prompts = asyncio.run(
            asyncio.wait_for(_prompts_de(servidor, nombre), TIMEOUT_S)
        )
    except Exception:
        return ()
    return comandos_de_prompts(prompts, nombre)


def _renombrar(comandos: list[Comando]) -> list[Comando]:
    """The commands with a name that is free in `comandos` itself.

    `nombre_sin_colision` compares against the ones already accepted, so each
    command is renamed against the list that will hold it —not against the list it
    came from— and the first prompt of a name keeps it.
    """
    vistos: list[Comando] = []
    for uno in comandos:
        vistos.append(
            replace(uno, nombre=nombre_sin_colision(uno.nombre, tuple(vistos)))
        )
    return vistos


def _almacen_declara() -> dict:
    """The product's MCP servers, by name, as the vendored settings store holds them.

    It is the SAME store `infrastructure/mcp/configuracion.py:337-362` opens —the
    vendor's own settings store, through its own singleton, with the cipher the
    state directory's key gives it— and not a second one. A `Vista` of that module is
    not enough, because a prompt needs the transport and the auth the server was
    configured with and a Vista carries neither; so the `MCPServer` bodies are read
    where `listar` reads the names from. The mapping is used to talk to the servers
    and is never echoed back anywhere.
    """
    try:
        from multiagentg.infrastructure.mcp.configuracion import _almacen

        almacen = _almacen()
    except Exception:
        return {}
    ajustes = almacen.load()
    crudo = (
        dict(
            getattr(getattr(ajustes, "agent_settings", None), "mcp_config", None) or {}
        )
        if ajustes
        else {}
    )
    return {str(nombre): servidor for nombre, servidor in crudo.items()}


def servidores_declara() -> list:
    """The MCP servers the product has declared, sorted by name.

    What `infrastructure/mcp.configuracion.listar` answers is the same mapping this
    reads —the store's own `mcp_config`, sorted by name— so the order is that one's.
    `listar` itself is NOT called, and that is the point: it opens with
    `_preparar_estado`, which writes `OH_PERSISTENCE_DIR` into the environment of the
    process that asks (`configuracion.py:322-334`, a `setdefault` that stays). A
    reader of the command menu is not a `mag server` or a `mag mcp add`: it reads, it
    does not adopt a state directory. Left in place, that variable redefines where
    every later write in this process lands —the store of a `mag mcp add` that
    inherited it goes to the default state directory instead of its own `--state-dir`,
    and the failure is a missing file somewhere else. Reading is a read.

    An empty list, not an error, when the store cannot be opened: a state directory
    that has never declared a server is a state directory with no servers, and
    `configuracion` already said why if there was something to say.
    """
    declarados = _almacen_declara()
    return [declarados[nombre] for nombre in sorted(declarados)]


def leer_de_servidores(servidores: Any) -> tuple[Comando, ...]:
    """The prompts of every server given, in the order they come.

    Two servers may declare a prompt with the same name: the first one keeps it and
    the others are told apart by a suffix (`domain.comando_def.deducir`), so a menu
    that is called by name never answers two things at once.
    """
    if not isinstance(servidores, list | tuple):
        return ()
    comandos: list[Comando] = []
    for servidor in servidores:
        nombre = str(getattr(servidor, "name", "") or "mcp")
        comandos.extend(leer_prompts(servidor, nombre))
    return tuple(_renombrar(comandos))


__all__ = [
    "PromptsMcpError",
    "comandos_de_prompts",
    "leer_de_servidores",
    "leer_prompts",
    "prompt_como_comando",
    "servidores_declara",
]
