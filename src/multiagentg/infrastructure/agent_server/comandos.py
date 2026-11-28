"""The commands of a conversation: files, plugins and the prompts of MCP (B-30).

The product reads command templates from markdown with frontmatter
(`infrastructure/comandos_tienda.cargar`, the search over a list of directories,
and `application/comandos.parsear_frontal` for the header), and the frontmatter
already carries `agent` and `model` —the CLI throws them away
(`presentation/cli.py:2032`), so a command cannot say which model, which agent or
which subagent it runs with. This is the catalog that keeps them, and it has three
sources, all of which end in the SAME command type (`domain.comando_def.Comando`):

- **a file** of the project layer, `<cwd>/.mag/comandos/*.md` (P-120): a template
  with frontmatter, the format that already exists, read by the same parser;
- **a plugin**, from the `commands/` folder the vendored plugin format names
  (`infrastructure/plugins/cargador.py:6`): the loader already gives the plugin's
  path, and that is all this needs —there is no second plugin reader here;
- **a prompt of an MCP server**, through `infrastructure/agent_server/mcp_prompts.py`.

What this module is NOT:

- it is not a second command renderer. A template is rendered by
  `infrastructure/comandos_tienda.renderizar` (`$ARGUMENTS`, `!`cmd``, `@file`),
  which stays the one; here the command is declared, catalogued and served;
- it is not a second permission surface. A command that RUNS something goes through
  the gate that already decides everything (`gate_ejecucion`), and its declared
  model/agent/subagent narrows what it may do —the same way a declared agent's
  definition narrows it (`domain.agent_def`);
- it does not read a file that is not one, and it does not guess a command name:
  a name comes from the file's own name, and a name that is not a command name is
  refused with its reason by `domain.comando_def.nombre_valido`.

Layer: infrastructure. It reads the project layer and the state directory, and it
registers the routes that show the catalog to whoever asks with the credential.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import Request

from multiagentg.domain.comando_def import ARCHIVO, Comando
from multiagentg.domain.comando_def import deducir as nombre_sin_colision
from multiagentg.domain.comando_def import fondo as catalogar

#: The folder of the project layer where a project's commands live (P-120), next to
#: `reglas/` and beside `instrucciones.toml` (`infrastructure/agent_server/instrucciones.py`).
CARPETA_MAG = ".mag"
#: The subfolder of a project's `.mag/` that holds its commands.
CARPETA_COMANDOS = "comandos"
#: The subfolder of an admitted plugin that holds its commands. The name is the
#: vendored plugin format's own (`infrastructure/plugins/cargador.py:6`).
CARPETA_PLUGIN = "commands"
#: How large a template file may be. A command is a prompt, not a repository.
TOPE_FICHERO = 256 * 1024


class ComandosError(ValueError):
    """Why the commands of a project cannot be read."""


def carpeta_de_proyecto(cwd: str | Path | None) -> Path | None:
    """`<cwd>/.mag/comandos`, or None when there is no working directory."""
    if not cwd:
        return None
    return Path(cwd) / CARPETA_MAG / CARPETA_COMANDOS


def _comando_de_fichero(ruta: Path) -> Comando:
    """One markdown template as the command it is, named by the file.

    A file that cannot be read, or whose header is not a valid declaration, carries
    its reason: the command is not adopted "to see what happens".
    """
    try:
        if ruta.stat().st_size > TOPE_FICHERO:
            raise ComandosError(
                f"el comando {ruta.name} es más grande que {TOPE_FICHERO} bytes"
            )
        texto = ruta.read_text(encoding="utf-8")
    except OSError as e:
        raise ComandosError(f"no se puede leer {ruta}: {e}") from None
    from multiagentg.domain.comando_def import desde_frontal

    return desde_frontal(texto, ARCHIVO, nombre=ruta.stem)


def leer_de_ficheros(cwd: str | Path | None) -> tuple[Comando, ...]:
    """The commands the project declares in `<cwd>/.mag/comandos/*.md`.

    No folder is no commands, not an error. The files are read in name order, so
    the catalog is the same whatever the directory listing order is.
    """
    carpeta = carpeta_de_proyecto(cwd)
    if carpeta is None or not carpeta.is_dir():
        return ()
    rutas = sorted(p for p in carpeta.glob("*.md") if p.is_file())
    return tuple(_sin_colisiones([_comando_de_fichero(ruta) for ruta in rutas]))


def leer_de_plugins(plugins: Any) -> tuple[Comando, ...]:
    """The commands an admitted plugin declares in its `commands/` folder.

    The loader gives the plugin's path and nothing else is needed: the folder name
    is the vendored format's, so the plugin is read where it already lives instead
    of being copied into another place. A plugin without that folder contributes
    nothing.
    """
    if not isinstance(plugins, list | tuple):
        return ()
    comandos: list[Comando] = []
    for plugin in plugins:
        base = getattr(plugin, "path", None)
        if not base:
            continue
        carpeta = Path(base) / CARPETA_PLUGIN
        if not carpeta.is_dir():
            continue
        comandos.extend(
            _comando_de_fichero(ruta)
            for ruta in sorted(p for p in carpeta.glob("*.md") if p.is_file())
        )
    return tuple(_sin_colisiones(comandos))


def _sin_colisiones(comandos: list[Comando]) -> list[Comando]:
    """The commands with a free name, keeping the first of each name.

    Two files, a file and a plugin, or two plugins may declare the same command
    name. The first keeps it and the rest are told apart by a suffix, so a menu
    that is called by name never answers two things at once.
    """
    vistos: list[Comando] = []
    for uno in comandos:
        vistos.append(
            replace(uno, nombre=nombre_sin_colision(uno.nombre, tuple(vistos)))
        )
    return vistos


def catalogo(cwd: str | Path | None, plugins: Any = ()) -> tuple[Comando, ...]:
    """Every command a conversation has: the project's and the plugins'.

    The MCP prompts are NOT read here: they are read by
    `infrastructure/agent_server/mcp_prompts.leer_de_servidores`, which talks to
    the network, and whoever wants them asks for them. One catalog, three sources,
    one command type.
    """
    comandos = [*leer_de_ficheros(cwd), *leer_de_plugins(plugins)]
    return catalogar(tuple(_sin_colisiones(comandos)))


def payload(comandos: tuple[Comando, ...]) -> list[dict[str, object]]:
    """The catalog as the route answers it: one object per command."""
    return [comando.payload() for comando in comandos]


def registrar_rutas(app, token: str, autenticar_peticion) -> None:
    """`GET /api/comandos` and `GET /api/comandos/mcp` of this surface (B-30).

    Same place, same credential and same shape as the other own surfaces of the
    server (`exportacion`, `references`, `plugins/superficie`): they authenticate
    themselves with the conversation surface's credential, so
    `_AuthAntesDelCuerpo` must not reject a caller that uses the vendor's session
    key.

    Two routes because they are two different costs: the first reads the project
    layer and the plugins that are already in memory, and answers immediately; the
    second talks to the servers and may wait for an answer. A client that wants the
    menu asks for the first and asks for the prompts when it wants them.
    """

    @app.get("/api/comandos")
    async def comandos_list(request: Request):
        autenticar_peticion(request, token)
        from multiagentg.infrastructure.agent_server import comandos as este

        return {"comandos": este.payload(este.catalogo(None, ()))}

    @app.get("/api/comandos/mcp")
    async def comandos_mcp_list(request: Request):
        autenticar_peticion(request, token)
        from multiagentg.infrastructure.agent_server import comandos as este
        from multiagentg.infrastructure.agent_server import mcp_prompts

        return {
            "prompts": este.payload(
                mcp_prompts.leer_de_servidores(mcp_prompts.servidores_declara())
            )
        }


__all__ = [
    "CARPETA_COMANDOS",
    "CARPETA_MAG",
    "CARPETA_PLUGIN",
    "ComandosError",
    "carpeta_de_proyecto",
    "catalogo",
    "leer_de_ficheros",
    "leer_de_plugins",
    "payload",
    "registrar_rutas",
]
