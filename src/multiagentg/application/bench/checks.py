"""Comprobaciones deterministas de lo que contesta un modelo.

Cada comprobación recibe el texto de la respuesta y devuelve `None` si lo
cumple, o el motivo por el que no. Leen texto, lo parsean (JSON, `ast`, bloques
SEARCH/REPLACE) y comparan; ninguna llama a un segundo modelo para que opine. Las
que ejecutan código del modelo son `FuncionSeComporta` y, solo si se le da un
ejecutor, `EdicionAnadeFuncion`; las dos lo hacen por el puerto `EjecutorPython`
(nada de procesos aquí: R4), no por su cuenta. Sin ejecutor no se ejecuta nada.
"""

import ast
import json
import operator
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from multiagentg.application.bench.ejecutor import EjecutorPython
from multiagentg.application.patching import (
    apply_search_replace,
    find_original_update_blocks,
)


class Comprobacion(Protocol):
    def revisar(self, respuesta: object) -> str | None:
        """None si la respuesta cumple; si no, el motivo en una frase.

        `respuesta` es el texto de la respuesta, o la lista de `tool_calls`
        nativos en las tareas que piden herramientas (P-066).
        """
        ...


_PRIMERA_VALLA = re.compile(r"```[\w+-]*[ \t]*\n(.*?)\n?```", re.DOTALL)
_LINEA_RESPUESTA = re.compile(
    r"^[ \t>*_`#-]*ANSWER[ \t*_`]*:[ \t*_`]*(.+?)[ \t*_`.]*$",
    re.IGNORECASE | re.MULTILINE,
)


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


def _texto(respuesta: object) -> str:
    """La parte de texto de una respuesta; vacía si son llamadas nativas.

    Las comprobaciones que leen texto reciben la respuesta en cualquiera de sus
    dos formas (P-066) y se quedan con el texto: unas llamadas nativas no son
    texto y dan cadena vacía, que es lo que esas comprobaciones deben ver.
    """
    return respuesta if isinstance(respuesta, str) else ""


@dataclass(frozen=True, slots=True)
class Contiene:
    texto: str

    def revisar(self, respuesta: object) -> str | None:
        if self.texto in _texto(respuesta):
            return None
        return f"falta {self.texto!r}"


@dataclass(frozen=True, slots=True)
class NoContiene:
    texto: str

    def revisar(self, respuesta: object) -> str | None:
        if self.texto not in _texto(respuesta):
            return None
        return f"no debía aparecer {self.texto!r}"


@dataclass(frozen=True, slots=True)
class ExactamenteIgual:
    """La respuesta, sin los espacios de los extremos, es justo `esperado`."""

    esperado: str

    def revisar(self, respuesta: object) -> str | None:
        if _texto(respuesta).strip() == self.esperado:
            return None
        return f"se esperaba exactamente {self.esperado!r}"


@dataclass(frozen=True, slots=True)
class SoloJson:
    """La respuesta entera es un JSON (sin texto ni vallas alrededor) igual a `esperado`."""

    esperado: object

    def revisar(self, respuesta: object) -> str | None:
        try:
            datos = json.loads(_texto(respuesta).strip())
        except ValueError:
            return "no es solo JSON válido"
        if _igual_json(datos, self.esperado):
            return None
        return "el JSON no tiene el contenido pedido"


@dataclass(frozen=True, slots=True)
class LlamadaNativa:
    """Una llamada nativa: `tool_calls` con el nombre y los argumentos de la API.

    No mira el texto (P-066): mira el campo `tool_calls` de la respuesta, que es
    `[{"id", "type": "function", "function": {"name", "arguments"}}]` con los
    argumentos en un JSON de texto. Exige exactamente una llamada, su nombre y
    que sus argumentos parseados sean los pedidos, con sus tipos.

    Acepta además la referencia de la tarea, que es esa misma respuesta
    serializada en JSON: es la forma de demostrar que la comprobación verifica
    algo sin llamar a ningún modelo.
    """

    nombre: str
    argumentos: dict[str, object]

    def revisar(self, respuesta: object) -> str | None:
        llamadas = _nativas(respuesta)
        if llamadas is None:
            return "la respuesta no trae tool_calls nativos"
        if len(llamadas) != 1:
            return f"se esperaba 1 llamada nativa, no {len(llamadas)}"
        llamada = llamadas[0]
        if not isinstance(llamada, dict):
            return "la llamada nativa no es un objeto"
        funcion = llamada.get("function")
        if not isinstance(funcion, dict):
            return "la llamada nativa no trae su function"
        nombre = funcion.get("name")
        if not isinstance(nombre, str) or not nombre:
            return "la llamada nativa no tiene nombre de herramienta"
        argumentos = funcion.get("arguments")
        if not isinstance(argumentos, str):
            return "los argumentos de la llamada no son un JSON en texto"
        try:
            datos = json.loads(argumentos)
        except ValueError:
            return "los argumentos de la llamada no son JSON válido"
        if not isinstance(datos, dict):
            return "los argumentos de la llamada no son un objeto JSON"
        if nombre != self.nombre:
            return f"llama a {nombre!r} en vez de {self.nombre!r}"
        if not _igual_json(datos, self.argumentos):
            return "los argumentos no son los pedidos (valores o tipos)"
        return None


def _nativas(respuesta: object) -> list | None:
    """La lista de `tool_calls`; None si la respuesta no es una respuesta nativa.

    Acepta las dos formas en que llega la misma respuesta (P-066): la lista de
    diccionarios de la API (tal cual, o serializada en JSON, que es la
    `reference` de la tarea) y la lista de `ToolCall` que devuelve el transporte,
    que es la misma llamada ya parseada.
    """
    if isinstance(respuesta, list):
        return [_como_dict(t) for t in respuesta]
    if isinstance(respuesta, str):
        try:
            datos = json.loads(respuesta)
        except ValueError:
            return None
        return datos if isinstance(datos, list) else None
    return None


def _como_dict(llamada: object) -> object:
    """Un `ToolCall` del transporte en la forma de diccionario de la API."""
    if isinstance(llamada, dict):
        return llamada
    nombre = getattr(llamada, "name", None)
    if isinstance(nombre, str):
        return {
            "id": getattr(llamada, "id", ""),
            "type": "function",
            "function": {
                "name": nombre,
                "arguments": str(getattr(llamada, "arguments", "")),
            },
        }
    return llamada


@dataclass(frozen=True, slots=True)
class RespuestaFinal:
    """La última línea `ANSWER: x` de la respuesta vale `esperada`."""

    esperada: str

    @staticmethod
    def _normalizar(valor: str) -> str:
        return valor.strip(" \t*_`.").upper()

    def revisar(self, respuesta: object) -> str | None:
        lineas = _LINEA_RESPUESTA.findall(_texto(respuesta))
        if not lineas:
            return "no termina con una línea «ANSWER: …»"
        dada = self._normalizar(lineas[-1])
        if dada == self._normalizar(self.esperada):
            return None
        return f"respondió {dada!r} en vez de {self.esperada!r}"


@dataclass(frozen=True, slots=True)
class FuncionSinSuma:
    """Una `def nombre(...)` con `parametros` parámetros, sin el operador +.

    Mira la forma y la restricción negativa, sin ejecutar nada. Que la función
    además haga lo que debe lo comprueba `FuncionSeComporta`.
    """

    nombre: str
    parametros: int

    def revisar(self, respuesta: object) -> str | None:
        try:
            arbol = ast.parse(_codigo(_texto(respuesta)))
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


#: Programa que se añade al código del modelo para llamar a su función con los
#: casos y escribir el veredicto en una línea que solo él sabe marcar. Los
#: marcadores `__…__` los sustituye `FuncionSeComporta`.
_ARNES = """

def _mag_igual(obtenido, esperado):
    if isinstance(esperado, bool) or isinstance(obtenido, bool):
        return obtenido is esperado
    if isinstance(esperado, (int, float)):
        return isinstance(obtenido, (int, float)) and obtenido == esperado
    return obtenido == esperado


def _mag_comprobar():
    import json

    nombre = __NOMBRE__
    fallos = []
    funcion = globals().get(nombre)
    if not callable(funcion):
        fallos.append("no define " + nombre)
    else:
        for argumentos, esperado in json.loads(__CASOS__):
            llamada = nombre + "(" + ", ".join(map(repr, argumentos)) + ")"
            try:
                obtenido = funcion(*argumentos)
            except BaseException as exc:
                fallos.append(llamada + " lanzó " + type(exc).__name__)
                continue
            if not _mag_igual(obtenido, esperado):
                fallos.append(
                    llamada + " devolvió " + repr(obtenido)[:60]
                    + " en vez de " + repr(esperado)
                )
    print(__MARCA__ + json.dumps(fallos), flush=True)


_mag_comprobar()
"""

#: Cuántos fallos se nombran en el motivo (con dos se entiende lo que pasa).
_FALLOS_EN_EL_MOTIVO = 2


def _comprobar_ejecutando(
    ejecutor: EjecutorPython,
    codigo: str,
    nombre: str,
    casos: tuple[tuple[tuple[object, ...], object], ...],
    plazo_s: float,
) -> str | None:
    """Ejecuta `codigo` con el arnés de `nombre` y `casos`; None si los cumple.

    El motivo dice qué pasó: la función devolvió otra cosa, lanzó, el código no
    terminó o escribió demasiado, o ni siquiera llegó a comprobarse.
    """
    marca = f"MAG-CHECK-{secrets.token_hex(8)}:"
    arnes = (
        _ARNES.replace("__NOMBRE__", repr(nombre))
        .replace("__CASOS__", repr(json.dumps([list(c) for c in casos])))
        .replace("__MARCA__", repr(marca))
    )
    try:
        ejecucion = ejecutor.ejecutar(codigo + arnes, plazo_s)
    except OSError as exc:
        return f"no se pudo ejecutar el código: {exc}"
    if ejecucion.agotado:
        return f"el código no terminó en {plazo_s:g} s (¿bucle infinito?)"
    if ejecucion.truncado:
        return "el código escribe demasiada salida"
    veredicto = next(
        (
            linea.removeprefix(marca)
            for linea in reversed(ejecucion.salida.splitlines())
            if linea.startswith(marca)
        ),
        None,
    )
    if veredicto is None:
        ultima = next(
            (
                linea
                for linea in reversed(ejecucion.errores.splitlines())
                if linea.strip()
            ),
            "",
        )
        if ejecucion.codigo != 0 and ultima:
            return f"el código falló al ejecutarse: {ultima.strip()[:200]}"
        return "el código terminó sin llegar a comprobar la función"
    try:
        fallos = json.loads(veredicto)
    except ValueError:
        return "el código terminó sin llegar a comprobar la función"
    if not fallos:
        return None
    return "; ".join(fallos[:_FALLOS_EN_EL_MOTIVO])


@dataclass(frozen=True, slots=True)
class FuncionSeComporta:
    """Ejecuta la `def nombre(...)` del modelo y compara lo que devuelve (P-070).

    `casos` son `((argumentos…), esperado)`. El código del modelo (el primer
    bloque entre vallas, o la respuesta entera) corre con sus casos por el
    `EjecutorPython`, que lo aísla y lo corta a los `plazo_s` segundos: un bucle
    infinito es una comprobación fallada, no una medición colgada. Es la
    contrapartida de `FuncionSinSuma`, que mira la forma y deja pasar
    `def add(a, b): return 0`.

    Sin ejecutor no se comprueba nada: falla diciendo que no se ejecutó, en vez
    de dar por buena una función que no ha corrido.
    """

    nombre: str
    casos: tuple[tuple[tuple[object, ...], object], ...]
    ejecutor: EjecutorPython | None = None
    plazo_s: float = 10.0

    def revisar(self, respuesta: object) -> str | None:
        if self.ejecutor is None:
            return "sin ejecutor: no se ejecutó el código para comprobarlo"
        return _comprobar_ejecutando(
            self.ejecutor,
            _codigo(_texto(respuesta)),
            self.nombre,
            self.casos,
            self.plazo_s,
        )


def _conserva_lineas(antes: str, despues: str) -> bool:
    """Toda línea con texto de `antes` sigue en `despues`, en el mismo orden."""
    quedan = iter(linea.rstrip() for linea in despues.splitlines())
    return all(
        linea.rstrip() in quedan for linea in antes.splitlines() if linea.strip()
    )


#: Tope de una constante y de un exponente al resolver aritmética sobre el árbol: lo
#: que pasa de aquí no es el `devuelve` de una tarea, y acotarlo es lo que impide
#: que `9 ** 9 ** 9` deje la comprobación calculando para siempre.
_TOPE_CONSTANTE = 10**12
_TOPE_EXPONENTE = 64

_OPERACIONES: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _numero_acotado(valor: object) -> int | float | None:
    """`valor` si es un número (no un booleano) dentro del tope; si no, None."""
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        return None
    return valor if abs(valor) <= _TOPE_CONSTANTE else None


def _valor_constante(nodo: ast.expr) -> int | float | None:
    """El valor de una expresión hecha solo de números y aritmética; None si no.

    Se evalúa sobre el árbol, sin ejecutar nada del modelo: `1 + 2` da 3. Lo que no
    es aritmética de literales (nombres, llamadas, comparaciones, booleanos), lo
    que divide por cero y lo que se sale de tope no se resuelve. `ast.literal_eval`
    no sirve: rechaza `1 + 2` (solo admite sumas para escribir complejos).
    """
    if isinstance(nodo, ast.Constant):
        return _numero_acotado(nodo.value)
    if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, ast.UAdd | ast.USub):
        operando = _valor_constante(nodo.operand)
        if operando is None:
            return None
        return _numero_acotado(operando if isinstance(nodo.op, ast.UAdd) else -operando)
    if isinstance(nodo, ast.BinOp):
        operacion = _OPERACIONES.get(type(nodo.op))
        izquierda = _valor_constante(nodo.left)
        derecha = _valor_constante(nodo.right)
        if operacion is None or izquierda is None or derecha is None:
            return None
        if isinstance(nodo.op, ast.Pow) and abs(derecha) > _TOPE_EXPONENTE:
            return None
        try:
            return _numero_acotado(operacion(izquierda, derecha))
        except ArithmeticError:
            return None
    return None


def _devuelve_constante(arbol: ast.Module, nombre: str, valor: int) -> bool:
    """`def nombre()` tiene algún `return` cuya aritmética de literales vale `valor`.

    Es una comprobación de forma: no sabe si ese `return` se alcanza.
    """
    for nodo in arbol.body:
        if not isinstance(nodo, ast.FunctionDef) or nodo.name != nombre:
            continue
        a = nodo.args
        if a.posonlyargs or a.args or a.vararg or a.kwonlyargs or a.kwarg:
            continue
        for hijo in ast.walk(nodo):
            if isinstance(hijo, ast.Return) and hijo.value is not None:
                encontrado = _valor_constante(hijo.value)
                if encontrado is not None and encontrado == valor:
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
    `devuelve`. Lo último se comprueba de dos maneras (P-082):

    - con `ejecutor`, ejecutándolo: el fichero resultante corre entero por el
      `EjecutorPython` (aislado, con `plazo_s`) y se compara lo que devuelve
      `nombre()`. Solo corre si todo lo anterior se cumplió;
    - sin él, sin ejecutar nada: alguno de sus `return` es aritmética de
      literales que vale `devuelve` (`return 1 + 2` vale 3). Es una comprobación
      de forma: no sabe si ese `return` se alcanza ni resuelve llamadas.
    """

    archivo: str
    contenido: str
    nombre: str
    devuelve: int
    ejecutor: EjecutorPython | None = None
    plazo_s: float = 10.0

    def revisar(self, respuesta: object) -> str | None:
        try:
            bloques = _bloques_de_edicion(_texto(respuesta), self.archivo)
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
        if self.ejecutor is not None:
            return _comprobar_ejecutando(
                self.ejecutor,
                texto,
                self.nombre,
                (((), self.devuelve),),
                self.plazo_s,
            )
        if not _devuelve_constante(arbol, self.nombre, self.devuelve):
            return f"no queda {self.nombre}() devolviendo {self.devuelve}"
        return None
