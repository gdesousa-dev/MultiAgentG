"""The project's instructions beside `AGENTS.md`: extra files, globs and URLs (B-30).

`infrastructure/reglas.py` reads, from the working directory up to the git top,
`AGENTS.md` and the `*.md` of `.mag/reglas/`: an instruction today can only be a
file with a fixed name. An extra file with another name, a glob that names several,
or an address to read from, cannot be declared.

This is that declaration, and it stays what the reader already is —a header that is
prepended to the prompt— only with two shapes next to the path:

- **glob**: a pattern relative to the working directory (`src/**/*.py`,
  `docs/*.md`), which the reader expands. A file named by a glob is the same thing
  as a file named directly, so it reads the same way and no rule decides it again.
- **url**: an address to read the instruction FROM. It is a destination, so it goes
  through the very same destination gate the agent's `webfetch` goes through
  (`brain_health.destinos.motivo_de_bloqueo_web`, P-117): loopback and link-local
  addresses are refused, because the instruction layer has no more reach than the
  agent.

What an instruction NEVER carries is a credential: the rule is
`domain.secretos.hallazgos` (P-121), the one the memories and the MCP writes obey,
applied to the URL and to the note. The reason names what was seen and never repeats
the credential back.

Pure domain: the model, the validation that only needs the text, and which shape a
declaration is. Reading the files, resolving the glob, fetching the URL and asking
the destination gate are infrastructure and live in
`infrastructure/agent_server/instrucciones.py`, next to the reader they extend.
"""

import re
from dataclasses import dataclass

from multiagentg.domain.secretos import hallazgos

#: The name of a declared shape that is a path or a glob inside the project.
GLOB = "glob"
#: The name of a declared shape that is an address to read from.
URL = "url"
#: What a declaration can be.
FORMAS = (GLOB, URL)
#: The default text of an instruction with no name: it declares no shape, so it is
#: only the text a conversation carries.
TEXTO = "text"

#: The version of the record, read the way `domain.references` reads its own.
VERSION = 1
#: The file a project declares its instructions in, inside `.mag/`.
FICHERO = "instrucciones.toml"
#: How many instructions a project may declare: the header goes into the prompt,
#: so an unbounded list would be an unbounded prompt.
MAX_INSTRUCCIONES = 50
#: The longest a glob or an address can be.
MAX_OBJETIVO = 2000
#: The longest a note can be.
MAX_NOTA = 500

#: A scheme with its separator. `C:/Users/u` is a Windows path, not a scheme, and
#: the very distinction `domain.references.kind_of` already makes.
_ESQUEMA = re.compile(r"^[a-z][a-z0-9+.\-]*://", re.IGNORECASE)


class InstruccionInvalida(ValueError):
    """Why this cannot be an instruction of a conversation."""


@dataclass(frozen=True, slots=True)
class Instruccion:
    """One instruction a project declares, and the text it contributes.

    `forma` says what `objetivo` is (`glob` or `url`); `texto` is what is prepended
    when the instruction is read. A declaration with only text is the fallback, so
    that a shape that cannot be resolved never loses what the instruction says.
    """

    forma: str
    objetivo: str
    texto: str = ""
    nota: str = ""


def forma_de(objetivo: str) -> str:
    """`url` when `objetivo` names a scheme with its separator, `glob` otherwise."""
    return URL if _ESQUEMA.match(objetivo) else GLOB


def negar_secretos(objetivo: str, nota: str = "") -> None:
    """Refuse a target or a note that carries a credential, with the kinds seen.

    `domain.secretos` is the single rule of the product (P-121): one function, one
    place, no second copy of the patterns. The reason says what was seen —a provider
    key, a credential assignment, an address with userinfo— and never the credential.
    """
    visto = hallazgos(objetivo) or hallazgos(nota)
    if visto:
        raise InstruccionInvalida(
            "an instruction cannot carry a credential: " + ", ".join(visto)
        )


def declaracion(datos: object) -> Instruccion:
    """Validate a raw `[[instrucciones]]` table and return its `Instruccion`.

    A table that is not one, a shape that is not a text, an empty target, or a
    target or a note that carries a credential is an `InstruccionInvalida` with its
    reason: a declaration is not accepted "to see what happens".
    """
    if not isinstance(datos, dict):
        raise InstruccionInvalida("cada [[instrucciones]] debe ser una tabla TOML")
    desconocidas = sorted(set(datos) - {"forma", "objetivo", "texto", "nota"})
    if desconocidas:
        raise InstruccionInvalida(
            "campo desconocido en la instrucción: "
            + ", ".join(repr(c) for c in desconocidas)
        )
    objetivo = _texto(datos.get("objetivo", ""), "objetivo")
    texto = _texto(datos.get("texto", ""), "texto")
    nota = _texto(datos.get("nota", ""), "nota")
    if len(objetivo) > MAX_OBJETIVO:
        raise InstruccionInvalida(
            f"el objetivo es más largo que {MAX_OBJETIVO} caracteres: "
            "no es un glob ni una dirección"
        )
    if len(nota) > MAX_NOTA:
        raise InstruccionInvalida(f"la nota es más larga que {MAX_NOTA} caracteres")
    forma_cruda = _texto(datos.get("forma", ""), "forma")
    if forma_cruda and forma_cruda not in FORMAS:
        raise InstruccionInvalida(
            f"forma no válida en una instrucción: {forma_cruda!r} "
            f"(una de {', '.join(FORMAS)})"
        )
    forma = forma_cruda or (forma_de(objetivo) if objetivo else TEXTO)
    if not objetivo and not texto:
        raise InstruccionInvalida(
            "una instrucción necesita un objetivo (glob o url) o su texto"
        )
    negar_secretos(objetivo, nota)
    return Instruccion(forma=forma, objetivo=objetivo, texto=texto, nota=nota)


def declaraciones(crudas: object) -> tuple[Instruccion, ...]:
    """The instructions a record declares, in order, with the cap applied.

    The list is the file's own: a malformed table carries its reason, and a list
    longer than `MAX_INSTRUCCIONES` is refused instead of silently truncated —the
    header is the prompt, so its size is a decision, not a surprise.
    """
    if crudas is None:
        return ()
    if not isinstance(crudas, list):
        raise InstruccionInvalida("instrucciones debe ser una lista de tablas")
    if len(crudas) > MAX_INSTRUCCIONES:
        raise InstruccionInvalida(
            f"hay {len(crudas)} instrucciones y el máximo es {MAX_INSTRUCCIONES}"
        )
    return tuple(declaracion(tabla) for tabla in crudas)


def _texto(valor: object, clave: str) -> str:
    if valor is None:
        return ""
    if not isinstance(valor, str):
        raise InstruccionInvalida(f"{clave} de una instrucción debe ser texto")
    return valor.strip()
