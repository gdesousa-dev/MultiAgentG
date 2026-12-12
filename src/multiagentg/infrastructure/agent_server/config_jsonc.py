"""JSONC in the configuration: a file the user brought reads as its TOML (F-4).

The product writes its configuration in TOML with tomlkit, which carries
comments and never breaks them. A user arriving from the reference product
writes JSONC instead —`//` and `/* */` comments, and a trailing comma before
`}` and `]` that JSON refuses and TOML has no word for—, so a file like that
was unreadable here for a reason that had nothing to do with what it declared.

This module reads it, and only that: one documented, bounded conversion from
JSONC text to the document the TOML reader produces, so downstream there is ONE
contract and not two. The rules, in order:

- the text is never run. No `eval` and no equivalent of one: it is `json.loads`
  over the same text with the comments and the trailing commas taken out;
- a comment that is not closed and a string that is not closed are errors with
  their line, never a cut where the text happened to look fine;
- the content of the file never travels in an error message: a line, the reason
  and the name of the file, which is what the TOML reader already says.

Bounded, concretely: a file above `TOPE_DE_CARACTERES` is refused before being
scanned, because a configuration is a few hundred lines of prose and a file
that size is a mistake or an attack, and neither is parsed to find out. The
conversion itself is one pass over the text: no recursion of its own and no
regular expression over the whole file.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.items import Table

#: The extensions that say JSONC on their own, without reading anything.
EXTENSIONES = frozenset({".jsonc"})

#: The extensions whose content is TOML whatever it starts with: a `.toml` that
#: begins with `{` is refused by the TOML reader with the reason it has always
#: been refused with, so the errors of that path do not change.
DE_TOML = frozenset({".toml", ".tml"})

#: A configuration file is prose-sized. A million characters is already a
#: mistake, and neither a mistake nor an attack is scanned to find out.
TOPE_DE_CARACTERES = 1_000_000


class JsoncInvalido(ValueError):
    """A JSONC that is not JSONC: the reason travels with its line."""


def es_jsonc(ruta: Path, texto: str = "") -> bool:
    """True when `ruta` is a JSONC file: by its extension, or by its opening.

    A `.jsonc` says so by its name. A file the product does not write —any other
    extension— whose content starts with `{` is JSON whatever it is called, and
    TOML cannot begin with `{`, so it is offered to this reader. A file the
    product does write —`prefs.toml`, `permisos.toml` and the rest— keeps its
    own path even when it starts with `{`.
    """
    extension = ruta.suffix.lower()
    if extension in EXTENSIONES:
        return True
    if extension in DE_TOML:
        return False
    return texto.lstrip("\ufeff \t\r\n").startswith("{")


def documento_de(texto: str) -> tomlkit.TOMLDocument:
    """The document this JSONC declares, in the shape the TOML reader gives.

    The sections are tables, the values are the items tomlkit builds and the key
    order is the file's, so the result is EQUAL to parsing the equivalent TOML:
    one contract for every reader downstream, and not two shapes that only look
    alike.
    """
    if len(texto) > TOPE_DE_CARACTERES:
        raise JsoncInvalido(
            f"el fichero tiene {len(texto)} caracteres, más de los "
            f"{TOPE_DE_CARACTERES} que puede tener una configuración"
        )
    datos = _objeto(texto)
    documento = tomlkit.document()
    for clave, valor in datos.items():
        documento[clave] = _valor(valor, str(clave))
    return documento


def _objeto(texto: str) -> dict[str, Any]:
    """The JSON object this text declares, with its errors carrying their line."""
    try:
        datos = json.loads(_sin_comentarios_ni_comas(texto))
    except ValueError as exc:
        raise JsoncInvalido(_motivo(exc)) from exc
    if not isinstance(datos, dict):
        raise JsoncInvalido(
            "línea 1: la configuración es un objeto JSON ({...}), no un valor suelto"
        )
    return datos


def _motivo(exc: ValueError) -> str:
    """The reason `json` gives, with its line, and none of the text."""
    # The decoder's message names what it expected ("Expecting value", "Extra
    # data"), never what it read: a configuration that carries a credential
    # does not get it echoed back through an error.
    linea = getattr(exc, "lineno", None)
    columna = getattr(exc, "colno", None)
    donde = ""
    if isinstance(linea, int):
        donde = f"línea {linea}"
        if isinstance(columna, int):
            donde += f", columna {columna}"
        donde += ": "
    return f"{donde}{getattr(exc, 'msg', exc)}"


def _valor(valor: Any, clave: str) -> Any:
    """One JSON value as the item the TOML reader would have built."""
    if isinstance(valor, Mapping):
        return _tabla(valor, clave)
    if isinstance(valor, list):
        return tomlkit.item([_valor(hijo, clave) for hijo in valor])
    if valor is None:
        raise JsoncInvalido(
            f"{clave}: null no es un valor de TOML: una configuración no lo declara"
        )
    return tomlkit.item(valor)


def _tabla(datos: Mapping, clave: str) -> Table:
    """One JSON object as the table the TOML reader would have built."""
    tabla = tomlkit.table()
    for nombre, valor in datos.items():
        ruta = f"{clave}.{nombre}" if clave else str(nombre)
        tabla[nombre] = _valor(valor, ruta)
    return tabla


def _sin_comentarios_ni_comas(texto: str) -> str:
    """The text with its comments and its trailing commas taken out.

    One pass, with the two facts a JSON scanner has anyway: whether the cursor
    is inside a string, and which comma was the last one written outside one. A
    `//` inside a string is text and not a comment; a comma followed only by
    whitespace and a `}` or `]` is the trailing comma JSONC allows, and only
    that one is dropped.

    The line structure is preserved —a block comment leaves behind the same
    newlines it covered— so a line number of the cleaned text is a line number
    of the file the user wrote.
    """
    salida: list[str] = []
    coma: int | None = None
    dentro = False
    linea = 1
    # The line where the open string began: the reason names it, which is the
    # line the user has to open the file at, and not the one the end of the
    # text happens to be in (the decoder says "starting at" for the same
    # reason).
    apertura = 1
    indice = 0
    while indice < len(texto):
        caracter = texto[indice]
        if dentro:
            salida.append(caracter)
            if caracter == "\\" and indice + 1 < len(texto):
                salida.append(texto[indice + 1])
                indice += 2
                continue
            if caracter == '"':
                dentro = False
            elif caracter == "\n":
                linea += 1
            indice += 1
            continue
        if caracter == '"':
            dentro = True
            apertura = linea
            salida.append(caracter)
            coma = None
            indice += 1
            continue
        if caracter == "/" and indice + 1 < len(texto):
            if texto[indice + 1] == "/":
                # A line comment runs to the newline, which is written below.
                corte = texto.find("\n", indice)
                indice = corte if corte >= 0 else len(texto)
                continue
            if texto[indice + 1] == "*":
                fin = texto.find("*/", indice + 2)
                if fin < 0:
                    raise JsoncInvalido(f"línea {linea}: comentario sin cerrar (/*)")
                saltos = texto.count("\n", indice, fin + 2)
                salida.append("\n" * saltos)
                linea += saltos
                indice = fin + 2
                continue
        salida.append(caracter)
        if caracter == "\n":
            linea += 1
            indice += 1
            continue
        if caracter.isspace():
            indice += 1
            continue
        if caracter == ",":
            coma = len(salida) - 1
            indice += 1
            continue
        if caracter in "}]" and coma is not None:
            salida[coma] = ""
        coma = None
        indice += 1
    if dentro:
        raise JsoncInvalido(f'línea {apertura}: cadena sin cerrar (")')
    return "".join(salida)
