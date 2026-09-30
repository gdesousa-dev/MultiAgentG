"""Comprobaciones deterministas de lo que contesta un modelo.

Cada comprobación recibe el texto de la respuesta y devuelve `None` si lo
cumple, o el motivo por el que no. Son puras: leen texto, lo parsean (JSON,
`ast`, bloques SEARCH/REPLACE) y comparan. Ninguna ejecuta código del modelo ni
llama a un segundo modelo para que opine.
"""

import ast
import json
import re
from dataclasses import dataclass
from typing import Protocol

from multiagentg.application.patching import (
    apply_search_replace,
    find_original_update_blocks,
)


class Comprobacion(Protocol):
    def revisar(self, respuesta: str) -> str | None:
        """None si la respuesta cumple; si no, el motivo en una frase."""
        ...


_UNA_VALLA = re.compile(r"\A```[\w+-]*[ \t]*\n(.*?)\n?```\Z", re.DOTALL)
_PRIMERA_VALLA = re.compile(r"```[\w+-]*[ \t]*\n(.*?)\n?```", re.DOTALL)
_LINEA_RESPUESTA = re.compile(
    r"^[ \t>*_`#-]*ANSWER[ \t*_`]*:[ \t*_`]*(.+?)[ \t*_`.]*$",
    re.IGNORECASE | re.MULTILINE,
)


def _sin_valla(texto: str) -> str:
    """El contenido si toda la respuesta es un único bloque entre vallas."""
    limpio = texto.strip()
    encontrado = _UNA_VALLA.match(limpio)
    return encontrado.group(1) if encontrado else limpio


def _codigo(texto: str) -> str:
    """El primer bloque entre vallas, o la respuesta entera si no hay vallas."""
    encontrado = _PRIMERA_VALLA.search(texto)
    return encontrado.group(1) if encontrado else texto


def _igual_json(a: object, b: object) -> bool:
    """Igualdad de valores JSON que no confunde True con 1 ni una lista con otra."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_igual_json(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(
            _igual_json(x, y) for x, y in zip(a, b, strict=True)
        )
    if isinstance(a, dict | list) or isinstance(b, dict | list):
        return False
    return a == b


@dataclass(frozen=True, slots=True)
class Contiene:
    texto: str

    def revisar(self, respuesta: str) -> str | None:
        if self.texto in respuesta:
            return None
        return f"falta {self.texto!r}"


@dataclass(frozen=True, slots=True)
class NoContiene:
    texto: str

    def revisar(self, respuesta: str) -> str | None:
        if self.texto not in respuesta:
            return None
        return f"no debía aparecer {self.texto!r}"


@dataclass(frozen=True, slots=True)
class ExactamenteIgual:
    """La respuesta, sin los espacios de los extremos, es justo `esperado`."""

    esperado: str

    def revisar(self, respuesta: str) -> str | None:
        if respuesta.strip() == self.esperado:
            return None
        return f"se esperaba exactamente {self.esperado!r}"


@dataclass(frozen=True, slots=True)
class SoloJson:
    """La respuesta entera es un JSON (sin texto ni vallas alrededor) igual a `esperado`."""

    esperado: object

    def revisar(self, respuesta: str) -> str | None:
        try:
            datos = json.loads(respuesta.strip())
        except ValueError:
            return "no es solo JSON válido"
        if _igual_json(datos, self.esperado):
            return None
        return "el JSON no tiene el contenido pedido"


@dataclass(frozen=True, slots=True)
class LlamadaHerramienta:
    """Una llamada a herramienta como JSON `{"tool": ..., "arguments": {...}}`."""

    nombre: str
    argumentos: dict[str, object]

    def revisar(self, respuesta: str) -> str | None:
        try:
            datos = json.loads(_sin_valla(respuesta))
        except ValueError:
            return "no es JSON válido"
        if not isinstance(datos, dict) or set(datos) != {"tool", "arguments"}:
            return "el JSON debe tener exactamente las claves tool y arguments"
        if datos["tool"] != self.nombre:
            return f"llama a {datos['tool']!r} en vez de {self.nombre!r}"
        if not _igual_json(datos["arguments"], self.argumentos):
            return "los argumentos no son los pedidos (valores o tipos)"
        return None


@dataclass(frozen=True, slots=True)
class RespuestaFinal:
    """La última línea `ANSWER: x` de la respuesta vale `esperada`."""

    esperada: str

    @staticmethod
    def _normalizar(valor: str) -> str:
        return valor.strip(" \t*_`.").upper()

    def revisar(self, respuesta: str) -> str | None:
        lineas = _LINEA_RESPUESTA.findall(respuesta)
        if not lineas:
            return "no termina con una línea «ANSWER: …»"
        dada = self._normalizar(lineas[-1])
        if dada == self._normalizar(self.esperada):
            return None
        return f"respondió {dada!r} en vez de {self.esperada!r}"


@dataclass(frozen=True, slots=True)
class FuncionSinSuma:
    """Una `def nombre(...)` con `parametros` parámetros, sin el operador +.

    Mira la forma y la restricción negativa: no ejecuta el código del modelo.
    """

    nombre: str
    parametros: int

    def revisar(self, respuesta: str) -> str | None:
        try:
            arbol = ast.parse(_codigo(respuesta))
        except SyntaxError:
            return "el código no es Python válido"
        funcion = next(
            (
                n
                for n in arbol.body
                if isinstance(n, ast.FunctionDef) and n.name == self.nombre
            ),
            None,
        )
        if funcion is None:
            return f"falta def {self.nombre}"
        argumentos = funcion.args
        total = len(argumentos.posonlyargs) + len(argumentos.args)
        if (
            total != self.parametros
            or argumentos.vararg
            or argumentos.kwonlyargs
            or argumentos.kwarg
        ):
            return f"{self.nombre} debe tener {self.parametros} parámetros"
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.BinOp | ast.AugAssign) and isinstance(
                nodo.op, ast.Add
            ):
                return "usa el operador +"
        if not any(isinstance(n, ast.Return) and n.value for n in ast.walk(funcion)):
            return "la función no devuelve nada"
        return None


def _conserva_lineas(antes: str, despues: str) -> bool:
    """Toda línea con texto de `antes` sigue en `despues`, en el mismo orden."""
    quedan = iter(linea.rstrip() for linea in despues.splitlines())
    return all(
        linea.rstrip() in quedan for linea in antes.splitlines() if linea.strip()
    )


def _devuelve_constante(arbol: ast.Module, nombre: str, valor: int) -> bool:
    for nodo in arbol.body:
        if not isinstance(nodo, ast.FunctionDef) or nodo.name != nombre:
            continue
        a = nodo.args
        if a.posonlyargs or a.args or a.vararg or a.kwonlyargs or a.kwarg:
            continue
        for hijo in ast.walk(nodo):
            if (
                isinstance(hijo, ast.Return)
                and isinstance(hijo.value, ast.Constant)
                and type(hijo.value.value) is int
                and hijo.value.value == valor
            ):
                return True
    return False


def _bloques_de_edicion(respuesta: str, archivo: str) -> list[tuple[str, str, str]]:
    """Los bloques (fichero, buscar, poner) de la respuesta; ValueError si están mal."""
    bloques = []
    for bloque in find_original_update_blocks(respuesta, valid_fnames=[archivo]):
        if len(bloque) != 3:
            continue
        fichero, original, nuevo = bloque
        bloques.append((fichero, original, nuevo))
    return bloques


@dataclass(frozen=True, slots=True)
class EdicionAnadeFuncion:
    """Bloques SEARCH/REPLACE que, aplicados a `contenido`, añaden `nombre()`.

    Usa el mismo parser y el mismo motor de reemplazo que el agente. Exige que
    los bloques solo toquen `archivo`, que encajen, que el resultado sea Python
    válido, que las líneas que ya había sigan ahí y que `nombre()` devuelva
    `devuelve`.
    """

    archivo: str
    contenido: str
    nombre: str
    devuelve: int

    def revisar(self, respuesta: str) -> str | None:
        try:
            bloques = _bloques_de_edicion(respuesta, self.archivo)
        except ValueError as exc:
            primera = str(exc).strip().splitlines()[-1]
            return f"bloques SEARCH/REPLACE mal formados ({primera})"
        if not bloques:
            return "no hay ningún bloque SEARCH/REPLACE"
        ajenos = sorted({f for f, _, _ in bloques if f != self.archivo})
        if ajenos:
            return f"toca ficheros que no debía: {ajenos}"
        texto = self.contenido
        for _fichero, original, nuevo in bloques:
            aplicado = apply_search_replace(texto, original, nuevo, fname=self.archivo)
            if aplicado is None:
                return "un bloque SEARCH no coincide con el fichero"
            texto = aplicado
        try:
            arbol = ast.parse(texto)
        except SyntaxError as exc:
            return f"el fichero resultante no es Python válido ({exc.msg})"
        if not _conserva_lineas(self.contenido, texto):
            return "cambia líneas que ya existían"
        if not _devuelve_constante(arbol, self.nombre, self.devuelve):
            return f"no queda {self.nombre}() devolviendo {self.devuelve}"
        return None
