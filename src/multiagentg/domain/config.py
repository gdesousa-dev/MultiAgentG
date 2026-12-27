"""The published schema of the product's own configuration (`prefs.toml`).

All of the product's configuration lives in ONE TOML file, `prefs.toml`, read
from the state folder with a project's own layer over it (P-120) and the
machine administrator's layers over both: there is no second configuration
format and no second reader. Until B-18 the contract of that
file was implicit — a default dictionary and a hand-written validation in
`infrastructure/agent_server/mag_api.py` — so nothing outside that module could
say what `prefs.toml` accepts without reading its code.

This module is that contract as DATA the product publishes:

- `esquema()` answers the whole schema as a JSON-ready dictionary: the file it
  governs, the layers it is read from with their precedence, the two
  substitution forms, every section with its keys, their types, their allowed
  values and their defaults. The guide `docs/guides/config-schema.md` says the
  same in prose, and a test keeps the two from drifting apart;
- `validar()` refuses a value against the schema, with the reason naming the
  key, so an invalid value fails against the published contract and not against
  a copy of it inside a reader;
- `referencia()` parses the `{env:VAR}` and `{file:path}` forms a text value
  may declare; resolving one —reading the environment, reading a file— is
  infrastructure and stays there, and a reference that cannot be resolved is
  an error naming what is missing, never an invented value;
- `avisos_de_migracion()` names the keys a document carries under a name the
  product no longer uses, so a file written by an older revision says which
  key holds it now.

Pure domain: no disk, no environment, no clock, no import of another layer. A
key is added HERE —one entry, with its type and its default— and the defaults,
the valid keys, the validation, the published schema and the guide follow from
it. The name pattern is `domain.brain.PROFILE_NAME`, the one every other name
of the product already answers to.
"""

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from multiagentg.domain.brain import PROFILE_NAME
from multiagentg.domain.settings import POLITICAS_UPDATE


class SchemaError(ValueError):
    """A value the published schema does not accept; the reason is the message."""


class _SinDefecto:
    """The sentinel of a key that is valid without a value in the default.

    A key without a default is not a key with a hidden one: it is only
    answered when the file declares it, exactly as `agent.definition` behaves
    (P-125), because for some keys an absent value is a decision the product
    honors (a budget with no caps) and inventing one would take it away.
    """

    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - only for debugging
        return "SIN_DEFECTO"


#: A key valid without an announced default. Published as a key WITHOUT a
#: `defecto` entry, which is how a consumer reads it.
SIN_DEFECTO = _SinDefecto()

#: The precedence the layers merge with, published as one sentence so that the
#: schema, the guide and `mag_api.leer_prefs` cannot each say their own.
PRECEDENCIA = (
    "state, then project, then system, then managed: each later layer wins, per "
    "key, for the keys it declares, so the project layer wins over the state "
    "folder and the administrator's layers win over both; a key a layer does "
    "not declare keeps the value below it. A key with a `limite` is one a "
    "project may only tighten: a looser value of it is held back and the "
    "user's, default included, stays"
)

#: How a value of a project is compared with the user's when the key is a limit
#: (ADR-0086). `Clave.valores` in order, the strictest first.
LIMITE_ORDEN = "order"
#: A switch that opens something: off is the strict side.
LIMITE_APAGADO = "off"
#: A number: the smaller, the stricter. No value is no limit.
LIMITE_MENOR = "lower"
#: The same, where 0 is written for "no limit".
LIMITE_MENOR_O_CERO = "lower, 0 = none"
#: A price the accounting adds up: the higher, the stricter. No value is none.
LIMITE_MAYOR = "higher"
#: Not comparable: only the user and the administrator set it.
LIMITE_PROPIO = "never"

#: The sections of `prefs.toml` that other modules read with models of their own
#: (`[presupuesto]`, `[websearch]`, `[code_mode]`, `[image_gen]`, `[server]`,
#: `[web]`, `[diagnostics]`).
#: With `SECCIONES` they are the closed set a system or managed document may
#: declare: a section outside it is refused there.
SECCIONES_EXTERNAS = (
    "presupuesto",
    "websearch",
    "code_mode",
    "image_gen",
    "server",
    "web",
    "diagnostics",
)

#: The limits of the sections other modules model. A key that is not here is a
#: choice and not a limit. A provider spends the user's credentials or money, so
#: a project does not choose it.
LIMITES_EXTERNOS: dict[str, dict[str, str]] = {
    "diagnostics": {"enabled": LIMITE_APAGADO},
    "presupuesto": {
        "monthly_workspace": LIMITE_MENOR,
        "monthly_user": LIMITE_MENOR,
        "monthly_agent": LIMITE_MENOR,
    },
    "websearch": {
        "enabled": LIMITE_APAGADO,
        "provider": LIMITE_PROPIO,
        "max_per_minute": LIMITE_MENOR,
        "cost_per_query": LIMITE_MAYOR,
    },
    "code_mode": {
        "max_code_bytes": LIMITE_MENOR,
        "timeout_s": LIMITE_MENOR,
        "cost_per_execution": LIMITE_MAYOR,
    },
    "image_gen": {
        "enabled": LIMITE_APAGADO,
        "provider": LIMITE_PROPIO,
        "max_references": LIMITE_MENOR,
        "cost_per_image": LIMITE_MAYOR,
    },
    "server": {
        "hostname": LIMITE_PROPIO,
        "cors": LIMITE_PROPIO,
        "env": LIMITE_PROPIO,
    },
}

#: The two forms a text value may be written with to not carry its value.
SUSTITUCION = (
    {
        "forma": "{env:VAR}",
        "fuente": "the environment of the process",
        "si_falta": "an error naming the variable, never an empty value",
    },
    {
        "forma": "{file:ruta}",
        "fuente": "the file, read as text with its surrounding blanks removed",
        "si_falta": "an error naming the path",
    },
)

#: The keys the product used to accept, mapped to the key that holds them now.
#: It is EMPTY on purpose: the history of `prefs.toml` (every revision of
#: `mag_api.py`, `git log --all -p`) shows no key of this file was ever
#: renamed —the only key ever dropped from the default, `agent.definition`,
#: stayed valid under the same name (P-125)— so an entry here would name a
#: migration that never happened. When one does, it goes here and every read
#: of a file carrying the old name warns with the new one, and the write that
#: used to answer "unknown key" names it too.
RENOMBRES: dict[str, str] = {}

#: A reference in a value: `{env:VAR}` or `{file:ruta}`. The target may carry
#: any character but braces, so a path with a colon (`C:/…`) is one.
_REFERENCIA = re.compile(r"\{(env|file):([^{}]+)\}")

#: The vocabulary of a keybind: the modifiers a combo may carry, each one at
#: most once, followed by ONE key that is not a modifier. It is declared next
#: to the type that refuses a combo (`atajo`, below) and not in the reader,
#: because the reason a keybind is refused names exactly this list —a second
#: copy of it would be a second list to refuse with.
MODIFICADORES_TECLA = ("ctrl", "shift", "alt", "meta")


@dataclass(frozen=True, slots=True)
class Clave:
    """One key of the schema: its type, its default and how it is refused.

    `tipo` is one of `bool`, `entero`, `texto`, `enum`, `nombre`, `atajo`,
    `globs` or `tabla`: the types this file declares today. `valores` holds the
    closed list of an enum, the modifier vocabulary of a keybind and `tabla` the
    keys of a nested table (`media.image`), whose own entries declare their
    defaults, so a nested table is not a second format.

    `defecto` is `SIN_DEFECTO` for a key valid without an announced value, and
    `como` the name the reasons use when it is not `seccion.clave`: the
    messages the product has always answered (`theme debe ser…`) are part of
    the contract, so the schema carries them instead of a reader rewriting
    them.

    `minimo` is the floor of an `entero` (1 = positive), the check a reader
    used to write by hand, and `vacio` whether an empty value is a value the
    product honors —`terminal.shell` is empty when the mount decides, which is
    not the same as a text nobody wrote—.

    `razon` is the reason of the key when the product's own words are not the
    generic ones of its type (`idle.unload_after debe ser segundos (0 =
    nunca)`): it replaces the type's reason, never the name of the key.

    `limite` says that a project may only tighten the key, and how the two values
    are compared (`afloja`); empty is a key a project sets freely.
    """

    tipo: str
    valores: tuple[str, ...] = ()
    defecto: Any = SIN_DEFECTO
    como: str = ""
    minimo: int = 1
    vacio: bool = False
    razon: str = ""
    limite: str = ""
    tabla: dict[str, "Clave"] = field(default_factory=dict)

    @property
    def sustituible(self) -> bool:
        """True when a text value may declare a `{env:}`/`{file:}` reference.

        Only the types whose value IS text accept one: a reference in a key the
        schema types as a boolean, a number or a list is refused with its
        reason instead of being coerced, because a value that is not text
        cannot become one by wishing.
        """
        return self.tipo in ("texto", "enum", "atajo")


#: The sections of `prefs.toml`, in the order a document is validated. Every
#: key the product reads per decision lives here once; the sections other
#: modules read out of the same file with models of their own —`[presupuesto]`
#: (B-34, `domain.budget`), `[websearch]` (B-41, `domain.websearch`)— are
#: named in the guide, not duplicated here: a second declaration of a key is a
#: second meaning for it.
SECCIONES: dict[str, dict[str, Clave]] = {
    "appearance": {
        "theme": Clave(
            tipo="enum",
            valores=("dark", "light", "auto"),
            defecto="dark",
            como="theme",
        ),
    },
    "general": {
        "auto_accept": Clave(
            tipo="bool", defecto=False, como="auto_accept", limite=LIMITE_APAGADO
        ),
        "wrap_lines": Clave(tipo="bool", defecto=True, como="wrap_lines"),
        "pinch_zoom": Clave(tipo="bool", defecto=False, como="pinch_zoom"),
        "terminal_placement": Clave(
            tipo="enum",
            valores=("side", "bottom"),
            defecto="side",
            como="terminal_placement",
        ),
        "follow_up": Clave(
            tipo="enum",
            valores=("steer", "queue"),
            defecto="steer",
            como="follow_up",
        ),
        "tabs": Clave(
            tipo="enum",
            valores=("horizontal", "vertical"),
            defecto="horizontal",
            como="tabs",
        ),
    },
    "notifications": {
        "enabled": Clave(tipo="bool", defecto=True),
    },
    "shortcuts": {
        "command_menu": Clave(
            tipo="atajo",
            valores=MODIFICADORES_TECLA,
            defecto="ctrl+k",
        ),
        "toggle_theme": Clave(
            tipo="atajo",
            valores=MODIFICADORES_TECLA,
            defecto="ctrl+shift+l",
        ),
    },
    "agent": {
        "mode": Clave(
            tipo="enum",
            valores=("plan", "build"),
            defecto="build",
            como="mode",
            limite=LIMITE_ORDEN,
        ),
        "permission": Clave(
            tipo="enum",
            valores=("preguntar", "automatico", "bypass"),
            defecto="preguntar",
            como="permission",
            limite=LIMITE_ORDEN,
        ),
        # P-125: valid without a value in the default. Absent means no agent
        # in force, which is a decision, so no key is invented for it. It is not
        # a limit of its own: the execution gate caps what the agent named may do.
        "definition": Clave(tipo="nombre"),
    },
    # B-26: the caps of `media.image`, whose model is `domain.media.ImageCaps`.
    "media": {
        "image": Clave(
            tipo="tabla",
            como="media.image",
            tabla={
                "auto_resize": Clave(tipo="bool", defecto=True),
                "max_width": Clave(tipo="entero", defecto=2000, limite=LIMITE_MENOR),
                "max_height": Clave(tipo="entero", defecto=2000, limite=LIMITE_MENOR),
                "max_base64_bytes": Clave(
                    tipo="entero", defecto=5242880, limite=LIMITE_MENOR
                ),
            },
        ),
    },
    # B-42: the runtime knobs of the polish set. What a value MEANS, where it
    # is applied and what a text becomes under a cap live in `domain/settings.py`
    # and in `infrastructure/agent_server/runtime_settings.py`, the same split
    # `domain.media` and `media_limits` already have; the keys, their types and
    # their defaults are declared HERE, so the reader projects them and the
    # validation refuses them with the words the product has always used. The
    # guide `docs/guides/runtime-settings.md` says what each one does.
    "terminal": {
        # An empty value is a value: "the mount decides", which is what the
        # product has always done when nothing is written. A project does not set
        # it: the shell is a program that runs with the first command allowed, and
        # the gate judges the command and not what reads it.
        "shell": Clave(tipo="texto", defecto="", vacio=True, limite=LIMITE_PROPIO),
    },
    "updates": {
        "mode": Clave(
            tipo="enum",
            valores=POLITICAS_UPDATE,
            defecto="notify",
        ),
    },
    "watcher": {
        "ignore": Clave(tipo="globs", defecto=[]),
    },
    "tool_output": {
        "max_lines": Clave(
            tipo="entero",
            defecto=0,
            minimo=0,
            limite=LIMITE_MENOR_O_CERO,
            razon="debe ser entero >= 0 (0 = sin tope)",
        ),
        "max_bytes": Clave(
            tipo="entero",
            defecto=0,
            minimo=0,
            limite=LIMITE_MENOR_O_CERO,
            razon="debe ser entero >= 0 (0 = sin tope)",
        ),
    },
    "idle": {
        "unload_after": Clave(
            tipo="entero",
            defecto=0,
            minimo=0,
            razon="debe ser segundos (0 = nunca)",
        ),
    },
}


def esquema() -> dict[str, Any]:
    """The schema as the product publishes it: JSON-ready, with no user value.

    The answer carries the file the schema governs, the layers with their
    precedence, the two substitution forms, every section with its keys (type,
    allowed values, default —omitted when the key has none— and whether a
    reference is accepted) and the migration table. It is the contract a
    consumer reads without importing a reader, and it never carries a value a
    user wrote: the defaults are the product's own.
    """
    return {
        "fichero": "prefs.toml",
        "capas": (
            {"nombre": "estado", "ruta": "<carpeta de estado>/prefs.toml"},
            {"nombre": "proyecto", "ruta": "<directorio>/.mag/prefs.toml"},
            {"nombre": "system", "ruta": "<system directory>/prefs.toml"},
            {
                "nombre": "managed",
                "ruta": "/Library/Managed Preferences/dev.multiagentg.app.plist "
                "(macOS only)",
            },
        ),
        "precedencia": PRECEDENCIA,
        "sustitucion": [dict(forma) for forma in SUSTITUCION],
        "secciones": {
            seccion: {
                "claves": {
                    clave: _clave_publicada(entrada)
                    for clave, entrada in claves.items()
                }
            }
            for seccion, claves in SECCIONES.items()
        },
        "renombres": dict(RENOMBRES),
    }


def _clave_publicada(entrada: Clave) -> dict[str, Any]:
    """One key as the published schema shows it."""
    publicada: dict[str, Any] = {"tipo": entrada.tipo}
    if entrada.tipo == "tabla":
        publicada["claves"] = {
            clave: _clave_publicada(hija) for clave, hija in entrada.tabla.items()
        }
        return publicada
    if entrada.valores:
        publicada["valores"] = list(entrada.valores)
    if entrada.defecto is not SIN_DEFECTO:
        publicada["defecto"] = entrada.defecto
    publicada["sustituible"] = entrada.sustituible
    if entrada.limite:
        publicada["limite"] = entrada.limite
    return publicada


def afloja(limite: str, propio: Any, ajeno: Any, valores: tuple[str, ...] = ()) -> bool:
    """Whether a project's value (`ajeno`) is looser than the user's (`propio`).

    A value of the user that cannot be compared is kept, so its own refusal is
    the one that is read; one of the project is let through for the same reason:
    whoever validates it says what is wrong.
    """
    if limite == LIMITE_PROPIO:
        return ajeno != propio
    if limite == LIMITE_APAGADO:
        return ajeno is True and propio is not True
    if limite == LIMITE_ORDEN:
        if ajeno not in valores:
            return False
        return propio not in valores or valores.index(ajeno) > valores.index(propio)
    if limite not in (LIMITE_MENOR, LIMITE_MENOR_O_CERO, LIMITE_MAYOR):
        return False
    if not _es_numero(ajeno):
        return False
    if propio is not None and not _es_numero(propio):
        return True
    if limite == LIMITE_MAYOR:
        return not ajeno >= (-math.inf if propio is None else propio)
    sin_tope = (None, 0) if limite == LIMITE_MENOR_O_CERO else (None,)
    # `not <=` and not `>`: a NaN is below nothing.
    return not (math.inf if ajeno in sin_tope else ajeno) <= (
        math.inf if propio in sin_tope else propio
    )


def _es_numero(valor: Any) -> bool:
    return isinstance(valor, int | float) and not isinstance(valor, bool)


def defectos() -> dict[str, dict[str, Any]]:
    """The default of every key that has one, in the shape the reader projects.

    A key without an announced default —and a nested table whose keys have
    none— is absent from the answer, which is what keeps `agent.definition`
    out of it (P-118/P-125): the default is a contract, so it is not widened
    with a value the product would have to invent.
    """
    salida: dict[str, dict[str, Any]] = {}
    for seccion, claves in SECCIONES.items():
        bloque: dict[str, Any] = {}
        for clave, entrada in claves.items():
            if entrada.tipo == "tabla":
                anidado = {
                    hija: nieta.defecto
                    for hija, nieta in entrada.tabla.items()
                    if nieta.defecto is not SIN_DEFECTO
                }
                if anidado:
                    bloque[clave] = anidado
            elif entrada.defecto is not SIN_DEFECTO:
                bloque[clave] = entrada.defecto
        salida[seccion] = bloque
    return salida


def claves_sin_defecto() -> dict[str, tuple[str, ...]]:
    """The keys valid without a value in the default, per section."""
    salida: dict[str, tuple[str, ...]] = {}
    for seccion, claves in SECCIONES.items():
        sin = tuple(
            clave
            for clave, entrada in claves.items()
            if entrada.tipo != "tabla" and entrada.defecto is SIN_DEFECTO
        )
        if sin:
            salida[seccion] = sin
    return salida


def claves_de(seccion: str) -> tuple[str, ...]:
    """The keys a section accepts: the ones in the default plus the ones
    valid without a value in it."""
    return tuple(SECCIONES[seccion])


def entrada(seccion: str, clave: str) -> Clave | None:
    """The schema's entry for `seccion.clave`, or None when it has none."""
    bloque = SECCIONES.get(seccion)
    if bloque is None:
        return None
    encontrada = bloque.get(clave)
    return encontrada if isinstance(encontrada, Clave) else None


def referencia(valor: Any) -> tuple[str, str] | None:
    """The reference a value declares, or None when it is just text.

    `{env:VAR}` names a variable of the environment and `{file:ruta}` a file;
    the target is everything between the braces, so a path with a colon is
    one. Anything else —a value that only looks like one, a non-text value—
    is text and stays as it is: a reader does not guess at spellings.
    """
    if not isinstance(valor, str):
        return None
    encontrada = _REFERENCIA.fullmatch(valor)
    if encontrada is None:
        return None
    return encontrada.group(1), encontrada.group(2).strip()


def renombre(clave: str) -> str:
    """The current name of a legacy key, or '' when it is not one."""
    return RENOMBRES.get(clave, "")


def avisos_de_migracion(documento: Mapping[str, Any]) -> tuple[str, ...]:
    """The warnings a document earns by carrying a legacy key.

    Both levels are walked —a key of its own and a key inside a section—
    because a rename can land in either. Each warning names the key as written
    and the key that holds it now, so a file from an older revision says what
    to change instead of being silently dropped by the projection.
    """
    avisos: list[str] = []
    for clave in documento:
        nuevo = renombre(str(clave))
        if nuevo:
            avisos.append(f"{clave} is now {nuevo}")
    for seccion, bloque in documento.items():
        if not isinstance(bloque, Mapping):
            continue
        for clave in bloque:
            antiguo = f"{seccion}.{clave}"
            nuevo = renombre(antiguo)
            if nuevo:
                avisos.append(f"{antiguo} is now {nuevo}")
    return tuple(avisos)


def validar(actual: Mapping[str, Any]) -> None:
    """A projected configuration against the published schema.

    The answer to a value outside the contract is an error naming the key and
    the reason, with the words the product has always used —they are part of
    the contract, not decoration—. A key valid without an announced default
    that the document does not carry is not checked: absent is its value.
    """
    for seccion, claves in SECCIONES.items():
        bloque = actual.get(seccion)
        if bloque is None:
            continue
        for clave, entrada in claves.items():
            if entrada.tipo == "tabla":
                _validar_tabla(seccion, clave, entrada, bloque.get(clave))
                continue
            if clave not in bloque and entrada.defecto is SIN_DEFECTO:
                continue
            _validar_valor(
                entrada.como or f"{seccion}.{clave}",
                entrada,
                bloque.get(clave, entrada.defecto),
            )


def _validar_tabla(seccion: str, clave: str, entrada: Clave, valor: Any) -> None:
    """A nested table: the shape first, then each of its keys."""
    como = entrada.como or f"{seccion}.{clave}"
    if not isinstance(valor, Mapping):
        raise SchemaError(f"{como} debe ser una tabla")
    for hija, nieta in entrada.tabla.items():
        if hija not in valor and nieta.defecto is SIN_DEFECTO:
            continue
        _validar_valor(f"{como}.{hija}", nieta, valor.get(hija, nieta.defecto))


def _atajo_valido(valor: str, modificadores: tuple[str, ...]) -> bool:
    """A keybind is modifiers plus one key, and nothing else.

    The shape is the one the interface presses: at least one modifier, at most
    one of each, no repetition, and a last part that is a key and not another
    modifier. A bare key is refused on purpose —it would fire on every press of
    that key while typing— and the reason says which vocabulary is accepted.
    """
    if not isinstance(valor, str):
        return False
    partes = [trozo.strip() for trozo in valor.lower().split("+")]
    if len(partes) < 2 or len(partes) > len(modificadores) + 1:
        return False
    if any(not parte for parte in partes):
        return False
    if len(set(partes)) != len(partes):
        return False
    if partes[-1] in modificadores:
        return False
    return all(parte in modificadores for parte in partes[:-1])


def _validar_valor(como: str, entrada: Clave, valor: Any) -> None:
    """One value of a known type, refused with the reason of its type.

    `entrada.razon` wins over the generic words of the type when the key has
    always refused with its own ones, and `entrada.vacio` decides whether the
    empty string is a value the product honors or one to refuse.
    """
    if entrada.tipo == "bool":
        if not isinstance(valor, bool):
            raise SchemaError(f"{como} debe ser bool")
        return
    if entrada.tipo == "entero":
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise SchemaError(entrada.razon or f"{como} debe ser entero positivo")
        if valor < entrada.minimo:
            raise SchemaError(entrada.razon or f"{como} debe ser entero positivo")
        return
    if entrada.tipo == "texto":
        if not isinstance(valor, str):
            raise SchemaError(entrada.razon or f"{como} debe ser texto")
        if not valor and not entrada.vacio:
            raise SchemaError(entrada.razon or f"{como} debe ser texto no vacío")
        return
    if entrada.tipo == "globs":
        if isinstance(valor, str) or not isinstance(valor, list | tuple):
            raise SchemaError(f"{como} debe ser una lista de globs")
        for glob in valor:
            if not isinstance(glob, str) or not glob.strip():
                raise SchemaError(f"cada glob de {como} debe ser texto no vacío")
        return
    if entrada.tipo == "enum":
        if valor not in entrada.valores:
            raise SchemaError(
                entrada.razon or f"{como} debe ser {_lista(entrada.valores)}"
            )
        return
    if entrada.tipo == "atajo":
        if not isinstance(valor, str) or not valor:
            raise SchemaError(f"{como} debe ser texto no vacío")
        if not _atajo_valido(valor, entrada.valores):
            raise SchemaError(
                f"{como} no es un atajo: modificadores "
                f"({', '.join(entrada.valores)}) y una tecla"
            )
        return
    if entrada.tipo == "nombre":
        if not isinstance(valor, str) or (
            valor and PROFILE_NAME.fullmatch(valor) is None
        ):
            raise SchemaError(
                f"{como} debe ser un nombre de agente (a-z, 0-9, _ o -) o vacío"
            )
        return
    raise SchemaError(f"{como}: unknown type in the schema ({entrada.tipo})")


def _lista(valores: tuple[str, ...]) -> str:
    """`dark, light o auto`: the closed list as the reasons have always said it."""
    return ", ".join(valores[:-1]) + " o " + valores[-1]
