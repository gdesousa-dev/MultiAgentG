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

Layer: infrastructure. It reads the project layer, the admitted plugins' folders and,
for their prompts, the servers —so it touches disk and, through the client the
vendored SDK builds, the network.

The route that LISTS commands is `mag_api`'s (`GET /api/comandos`,
`mag_api.py:1149-1160`): it answers the names of the state layer's templates and its
contract is pinned by its own test, so this module does not hang a second one beside
it. What it does is give a command its declaration —one type, three sources— for
whoever shows or runs it.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

from multiagentg.domain.comando_def import ARCHIVO, Comando, comando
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


def desde_frontal(texto: str, origen: str, nombre: str = "") -> Comando:
    """A command from its frontmatter, through the parser that already exists.

    `application/comandos.parsear_frontal` returns
    `(description, agent, model, body)` —the format the templates already have— so
    the SAME parser reads a file command and a plugin command. `subagent` is read
    from the same frontmatter, which `parsear_frontal` does not carry because it
    never had a field for it; the reading is the same one it does, over the same
    header, so there is no second frontmatter reader.

    It lives HERE and not in the domain, on purpose: the header's parser is
    `application`'s, and a domain module that imported it would be a layer looking
    upward (`mag capas`, R2). The domain holds the type and the validation; reading
    a file to fill it is infrastructure's job.
    """
    from multiagentg.application.comandos import parsear_frontal

    descripcion, agente, modelo, cuerpo = parsear_frontal(texto)
    return comando(
        nombre=nombre or _nombre_de(texto, cuerpo),
        origen=origen,
        cuerpo=cuerpo,
        descripcion=descripcion,
        modelo=modelo,
        agente=agente,
        subagente=_campo(texto, "subagent"),
    )


def _nombre_de(texto: str, cuerpo: str) -> str:
    """The name a frontmatter may declare (`name:`) when the caller has none.

    The file's own name is the usual one and it is the reader who knows it; this is
    the fallback, so that a command that declares itself is not nameless.
    """
    for linea in texto.splitlines():
        if ":" in linea:
            clave, _, valor = linea.partition(":")
            if clave.strip().lower() == "name":
                return valor.strip()
    return cuerpo.strip().splitlines()[0][:64].lower() if cuerpo.strip() else "comando"


def _campo(texto: str, clave: str) -> str | None:
    """One value of the frontmatter as text, or None when it is not declared.

    It reads the same header `application.comandos.parsear_frontal` splits on, for a
    field that one does not return.
    """
    if not texto.startswith("---"):
        return None
    fin = texto.find("---", 3)
    if fin < 0:
        return None
    for linea in texto[3:fin].splitlines():
        if ":" not in linea:
            continue
        nombre, _, valor = linea.partition(":")
        if nombre.strip().lower() == clave:
            return valor.strip() or None
    return None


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
    """Nothing to register: the command surface already exists (B-30).

    `mag_api` owns `GET /api/comandos` —the NAMES of the state layer's templates
    (`<state>/comandos/*.md`, plus `init`), behind `_check_bearer_or_401`, with a
    contract its own test pins (`tests/multiagentg/test_mag_api.py:115-121` answers
    `{"comandos": ["init", "eco"]}`). Hanging a second `/api/comandos` beside it
    would not widen it: `register_mag_api` runs first inside
    `agent_server._registrar_rutas_propias`, so FastAPI would answer that one and
    this module's would never be reached —a route that looks mounted and is not.

    So this revision declares the command (the reader above, and
    `domain.comando_def.Comando` as the one type three sources end in) and does NOT
    touch the route that lists them. Widening that route to carry what a command
    declares —its model, its agent, its subagent— and the two sources it does not
    read yet (a project's `.mag/comandos/`, a plugin's `commands/` and a server's
    prompts) is a `mag_api` change, and it is not this one's edit surface.
    """
    return None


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
]
