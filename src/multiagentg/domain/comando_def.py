"""A declared command: template with its model, its agent or its subagent (B-30).

`application/comandos.py:parsear_frontal` already parses a command template's
frontmatter and returns `(description, agent, model, body)`, but the only consumer
(`presentation/cli.py`) throws two of the three away
(`_desc, _agente, _modelo, cuerpo = ...`): a command CANNOT say which model, which
agent or which subagent it runs with, so it always runs with whatever the caller
happens to have. The templates themselves already carry those fields —that is what
the reference product's commands do— so this is the declaration of what is already
written, not a new format.

What a command declares:

- **model** — the model the command runs with. It is NOT an id resolved against a
  registry here: it names one, the same way a declared agent names its brain
  (`domain.agent_def.AgentDefinition.brain`), and resolving it is the caller's job.
  Nothing infers an identifier from a name in this layer.
- **agent** — the declared agent the command runs as, so its rules and its tools
  decide instead of the global ones.
- **subagent** — the name of a subagent this command dispatches to. A subagent is
  an agent of the same registry that works under another one, so one field naming it
  is enough; there is no second registry and no second agent type.

Where a command comes from is somebody else's business, and there are three sources
that all end here:

- a **file** — a markdown template with frontmatter, the one
  `infrastructure/agent_server/instrucciones.py` reads from `.mag/comandos/`;
- a **plugin** — the `commands/` folder the vendored plugin format already names
  (`infrastructure/plugins/cargador.py:6`), declared but not wired until now;
- an **MCP prompt** — what a server exposes as a prompt. It is a template with a
  name and arguments, which is exactly what a command is, so it is surfaced as one
  instead of being invisible.

This module is the type and the validation: what a command IS, what it may declare
and which source it came from. Pure domain, no I/O.
"""

import re
from dataclasses import dataclass, field

#: The name a model, an agent or a subagent may have: the same profile name
#: `domain.brain.PROFILE_NAME` admits, so one name means one thing in every layer.
NOMBRE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")

#: The file a project's commands come from, one markdown template each.
ARCHIVO = "file"
#: The `commands/` folder of an admitted plugin.
PLUGIN = "plugin"
#: A prompt a MCP server exposes.
MCP = "mcp"
#: Every source a command may come from.
ORIGENES = (ARCHIVO, PLUGIN, MCP)

#: How many commands a catalog may hold. It is a finite menu, not a stream.
MAX_COMANDOS = 200


class ComandoInvalido(ValueError):
    """Why this cannot be a command of the product."""


@dataclass(frozen=True, slots=True)
class Comando:
    """One command: its name, what it declares, and where it came from.

    `modelo`, `agente` and `subagente` are the three things a command may declare
    and all three are optional: a command that declares none runs with whatever the
    caller has, which is what every command did before this existed. `cuerpo` is the
    template, kept as it is on disk; rendering it (`$ARGUMENTS`, `!`cmd``, `@files`)
    is `application/comandos.py`'s job and is not repeated here.
    """

    nombre: str
    origen: str
    cuerpo: str = ""
    descripcion: str = ""
    modelo: str | None = None
    agente: str | None = None
    subagente: str | None = None
    #: The server an MCP prompt came from. Empty for the others: a command is
    #: identified by its name, and the server is what disambiguates two prompts
    #: with the same name.
    servidor: str = ""
    argumentos: tuple[str, ...] = field(default_factory=tuple)

    def payload(self) -> dict[str, object]:
        """The command as the route answers it and as a catalog holds it."""
        return {
            "nombre": self.nombre,
            "origen": self.origen,
            "cuerpo": self.cuerpo,
            "descripcion": self.descripcion,
            "modelo": self.modelo,
            "agente": self.agente,
            "subagente": self.subagente,
            "servidor": self.servidor,
            "argumentos": list(self.argumentos),
        }


def nombre_valido(nombre: object) -> str:
    """The name as text, or `ComandoInvalido` with why it is not one.

    A command is called by name, so its name cannot be empty, carry a separator of
    another identity (`:` is the MCP one) or be a path: a name that could be
    something else is a name two things answer to.
    """
    if not isinstance(nombre, str):
        raise ComandoInvalido("el nombre de un comando no es texto")
    texto = nombre.strip()
    if not texto:
        raise ComandoInvalido("el nombre de un comando está vacío")
    if ":" in texto or "/" in texto or "\\" in texto:
        raise ComandoInvalido(
            f"el nombre de un comando no puede llevar ':' ni un separador de ruta: {texto!r}"
        )
    if NOMBRE.fullmatch(texto) is None:
        raise ComandoInvalido(
            f"nombre de comando no válido: {texto!r} (a-z, 0-9, _, . o -, máx 64)"
        )
    return texto


def _declarado(valor: object, clave: str) -> str | None:
    """One of `modelo`/`agente`/`subagente`: text or None, never anything else."""
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ComandoInvalido(f"{clave} de un comando debe ser texto o no estar")
    texto = valor.strip()
    if not texto:
        return None
    if NOMBRE.fullmatch(texto) is None:
        raise ComandoInvalido(
            f"{clave} de un comando no válido: {texto!r} (a-z, 0-9, _, . o -, máx 64)"
        )
    return texto


def comando(
    *,
    nombre: object,
    origen: str,
    cuerpo: str = "",
    descripcion: str = "",
    modelo: object = None,
    agente: object = None,
    subagente: object = None,
    servidor: str = "",
    argumentos: object = (),
) -> Comando:
    """Build a command, checking its name and what it declares.

    It is the single door for the three sources: a file, a plugin and an MCP prompt
    arrive as raw text and leave as one `Comando`, so a source cannot smuggle in a
    field another one does not have.
    """
    if origen not in ORIGENES:
        raise ComandoInvalido(
            f"origen de comando no válido: {origen!r} (uno de {', '.join(ORIGENES)})"
        )
    nombre_limpio = nombre_valido(nombre)
    if not isinstance(cuerpo, str):
        raise ComandoInvalido("el cuerpo de un comando no es texto")
    if not isinstance(descripcion, str):
        raise ComandoInvalido("la descripción de un comando no es texto")
    if not isinstance(servidor, str):
        raise ComandoInvalido("el servidor de un comando no es texto")
    args = tuple(argumentos) if isinstance(argumentos, list | tuple) else None
    if args is None or any(not isinstance(a, str) or not a.strip() for a in args):
        raise ComandoInvalido("los argumentos de un comando deben ser texto no vacío")
    return Comando(
        nombre=nombre_limpio,
        origen=origen,
        cuerpo=cuerpo,
        descripcion=descripcion.strip(),
        modelo=_declarado(modelo, "modelo"),
        agente=_declarado(agente, "agente"),
        subagente=_declarado(subagente, "subagente"),
        servidor=servidor.strip(),
        argumentos=args,
    )


def desde_frontal(texto: str, origen: str, nombre: str = "") -> Comando:
    """A command from its frontmatter, through the parser that already exists.

    `application/comandos.parsear_frontal` returns
    `(description, agent, model, body)` —the format the templates already have— so
    the SAME parser reads a file command and a plugin command. `subagent` is read
    from the same frontmatter, which `parsear_frontal` does not carry because it
    never had a field for it; the reading is the same one it does, on the same
    header, so there is no second frontmatter reader.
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


def _nombre_de(texto: str, cuerpo: str) -> str:
    """The name a frontmatter may declare (`name:`) when the caller has none.

    The file's own name is the usual one and it is the reader who knows it; this is
    the fallback so that a command that declares itself is not nameless.
    """
    for linea in texto.splitlines():
        if ":" in linea:
            clave, _, valor = linea.partition(":")
            if clave.strip().lower() == "name":
                return valor.strip()
    return cuerpo.strip().splitlines()[0][:64].lower() if cuerpo.strip() else "comando"


def deducir(nombre: str, previos: tuple[Comando, ...]) -> str:
    """`nombre` with `-2`, `-3`… appended if an earlier command already has it.

    Two sources may carry the same name —two MCP servers often do. The first one
    keeps it and the rest are told apart by a suffix, so a command that is called by
    name is never ambiguous and nothing is silently dropped.
    """
    if not any(previo.nombre == nombre for previo in previos):
        return nombre
    for indice in range(2, MAX_COMANDOS + 2):
        candidato = f"{nombre}-{indice}"
        if not any(previo.nombre == candidato for previo in previos):
            return candidato
    return nombre


def fondo(comandos: tuple[Comando, ...]) -> tuple[Comando, ...]:
    """The catalog capped, keeping the first ones and dropping the rest.

    A catalog is a menu. Past `MAX_COMANDOS` the later ones are dropped, not the
    earlier ones: the first is what the caller asked for.
    """
    return comandos[:MAX_COMANDOS]


__all__ = [
    "ARCHIVO",
    "MAX_COMANDOS",
    "MCP",
    "ORIGENES",
    "PLUGIN",
    "Comando",
    "ComandoInvalido",
    "comando",
    "deducir",
    "desde_frontal",
    "fondo",
    "nombre_valido",
]
