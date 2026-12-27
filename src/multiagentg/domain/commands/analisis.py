"""Qué hace un guion de shell, leído sin ejecutarlo: programas, operandos y redirecciones.

`classify` le pone un riesgo al guion; la puerta de ejecución necesita además lo
que da este módulo para aplicar las reglas de permisos con rigor, porque una
regla léxica como `rm *` se salta con solo cambiar la forma del mismo comando:

- Las comillas se resuelven: `"rm" x`, `r""m x`, `\\rm x` y `$'\\x72m' x` son el
  programa `rm`, igual que lo ve el shell tras quitarlas.
- Se baja a lo que el guion lanza por dentro: los guiones de `sh -c '…'`,
  `bash -lc`, `pwsh -Command` (y `-EncodedCommand`), `cmd /c` y `eval`, y los
  comandos que solo envuelven a otro (`env`, `sudo`, `nohup`, `timeout`,
  `xargs`, `find -exec`…).
- Un programa que solo se sabe ejecutando (`$c x`, `$(cual rm) x`, `/bin/r?`) no
  se inventa: se marca como `dinamico` para que quien decide no lo dé por bueno.
- Se recogen los ficheros que el guion lee o escribe por redirección, en
  cualquier comando.

No ejecuta nada ni toca el disco. No es un intérprete: lo que no puede leer por
entero (un valor que solo existe al expandir, un guion que viene de un fichero)
lo dice, no lo adivina.
"""

import base64
import binascii
import re
from dataclasses import dataclass, field

from tree_sitter import Node

from multiagentg.domain.commands.views import (
    ShellCommand,
    ShellProgram,
    iter_commands,
    node_text,
    parse_shell_program,
)

__all__ = [
    "Analisis",
    "Invocacion",
    "Palabra",
    "analizar_guion",
    "comandos_de_find",
    "raices_de_find",
]

#: Cuántos guiones anidados se siguen antes de darse por vencido (y marcar dinámico).
PROFUNDIDAD_MAXIMA = 6

_SHELLS = frozenset(
    {"sh", "bash", "dash", "zsh", "ksh", "ash", "csh", "tcsh", "fish", "mksh"}
)
_POWERSHELL = frozenset({"pwsh", "powershell"})
_CLUSTER_C = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
_ASIGNACION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_BRACE = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")

#: Envoltorios de un comando: `(opciones que llevan valor, posicionales que se saltan)`.
_ENVOLTORIOS: dict[str, tuple[frozenset[str], int]] = {
    "env": (frozenset({"-u", "--unset", "-C", "--chdir"}), 0),
    "sudo": (
        frozenset({"-u", "-g", "-h", "-p", "-C", "-T", "-r", "-t", "-U", "-D", "-R"}),
        0,
    ),
    "doas": (frozenset({"-u", "-C"}), 0),
    "nohup": (frozenset(), 0),
    "exec": (frozenset({"-a"}), 0),
    "command": (frozenset(), 0),
    "builtin": (frozenset(), 0),
    "time": (frozenset({"-f", "-o", "--format", "--output"}), 0),
    "nice": (frozenset({"-n", "--adjustment"}), 0),
    "timeout": (frozenset({"-s", "-k", "--signal", "--kill-after"}), 1),
    "xargs": (
        frozenset({"-I", "-i", "-n", "-L", "-P", "-s", "-a", "-d", "-E", "-l"}),
        0,
    ),
}
_CON_ASIGNACIONES = frozenset({"env", "sudo", "doas"})
_EXEC_DE_FIND = frozenset({"-exec", "-execdir", "-ok", "-okdir"})

_ESCAPES_ANSI = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}
_ESCAPES_COMILLAS_DOBLES = frozenset('$`"\\\n')


@dataclass(frozen=True, slots=True)
class Palabra:
    """El valor de una palabra del guion: literal, o su fuente si solo se sabe ejecutando.

    `texto` es lo que queda tras quitar comillas y escapes como lo hace bash;
    `crudo`, la palabra tal como se escribió sin las comillas de fuera. Se
    distinguen en las rutas de Windows: `C:\\Users\\yo` se escribe con barras
    invertidas que bash leería como escapes, y el terminal de Windows las usa.
    `crudo` no entra en la comparación.
    """

    texto: str
    literal: bool
    crudo: str = field(default="", compare=False)

    @property
    def formas(self) -> tuple[str, ...]:
        """Las formas distintas de leer la palabra: `texto` y, si difiere, `crudo`."""
        if not self.crudo or self.crudo == self.texto:
            return (self.texto,)
        return (self.texto, self.crudo)


@dataclass(frozen=True, slots=True)
class Invocacion:
    """Un comando simple: el programa (sin ruta ni `.exe`) y sus palabras, ya sin comillas."""

    programa: str | None
    palabras: tuple[Palabra, ...]
    original: str

    @property
    def canonico(self) -> str | None:
        """`programa palabra…` con las comillas quitadas; None si el programa es dinámico."""
        if self.programa is None:
            return None
        return " ".join([self.programa, *(palabra.texto for palabra in self.palabras)])


@dataclass(frozen=True, slots=True)
class Analisis:
    """Todo lo que el guion lanza, por fuera y por dentro de sus guiones anidados."""

    invocaciones: tuple[Invocacion, ...] = ()
    lecturas: tuple[Palabra, ...] = ()
    escrituras: tuple[Palabra, ...] = ()
    #: Algún programa, o el guion de un `-c`, solo se conoce al ejecutar.
    dinamico: bool = False


@dataclass(slots=True)
class _Acumulado:
    invocaciones: list[Invocacion] = field(default_factory=list)
    lecturas: list[Palabra] = field(default_factory=list)
    escrituras: list[Palabra] = field(default_factory=list)
    dinamico: bool = False


@dataclass(frozen=True, slots=True)
class _Hijo:
    """Lo que un comando lanza por dentro: un guion, u otro comando que envuelve."""

    script: str | None = None
    programa: Palabra | None = None
    palabras: tuple[Palabra, ...] = ()


def _sin_escapes(texto: str) -> tuple[str, bool]:
    """Quita las barras de una palabra sin comillas; dice si lleva comodines."""
    salida: list[str] = []
    comodin = False
    i = 0
    while i < len(texto):
        caracter = texto[i]
        if caracter == "\\":
            if i + 1 < len(texto) and texto[i + 1] != "\n":
                salida.append(texto[i + 1])
            i += 2
            continue
        if caracter in "*?[":
            comodin = True
        salida.append(caracter)
        i += 1
    return "".join(salida), comodin


def _entre_comillas_dobles(texto: str) -> str:
    salida: list[str] = []
    i = 0
    while i < len(texto):
        caracter = texto[i]
        if (
            caracter == "\\"
            and i + 1 < len(texto)
            and texto[i + 1] in _ESCAPES_COMILLAS_DOBLES
        ):
            if texto[i + 1] != "\n":
                salida.append(texto[i + 1])
            i += 2
            continue
        salida.append(caracter)
        i += 1
    return "".join(salida)


def _numero(texto: str, desde: int, digitos: str, largo: int) -> tuple[str, int]:
    fin = desde
    while fin < len(texto) and fin - desde < largo and texto[fin] in digitos:
        fin += 1
    return texto[desde:fin], fin


def _ansi(texto: str) -> str:
    """El valor de `$'…'`: lo que el shell saca tras interpretar sus escapes."""
    salida: list[str] = []
    i = 0
    while i < len(texto):
        caracter = texto[i]
        if caracter != "\\" or i + 1 >= len(texto):
            salida.append(caracter)
            i += 1
            continue
        siguiente = texto[i + 1]
        i += 2
        if siguiente in _ESCAPES_ANSI:
            salida.append(_ESCAPES_ANSI[siguiente])
            continue
        if siguiente in "xuU":
            largo = {"x": 2, "u": 4, "U": 8}[siguiente]
            cifras, i = _numero(texto, i, "0123456789abcdefABCDEF", largo)
        elif siguiente in "01234567":
            cifras, i = _numero(texto, i - 1, "01234567", 3)
        else:
            salida.append("\\" + siguiente)
            continue
        if not cifras:
            salida.append("\\" + siguiente)
            continue
        try:
            salida.append(chr(int(cifras, 8 if siguiente in "01234567" else 16)))
        except ValueError, OverflowError:
            salida.append("\\" + siguiente)
    return "".join(salida)


def _valor(nodo: Node, datos: bytes) -> Palabra:
    """El valor de una palabra, con las comillas resueltas.

    Literal es lo que el shell deja tal cual. Si la palabra lleva una expansión
    (`$x`, `$(…)`), un comodín o una llave que se abre en varias, su valor solo se
    sabe ejecutando: se devuelve su fuente (lo más cercano que hay) y no literal.
    """
    fuente = datos[nodo.start_byte : nodo.end_byte].decode()
    tipo = nodo.type
    if tipo in ("word", "number"):
        texto, comodin = _sin_escapes(fuente)
        return Palabra(texto, not comodin and not _BRACE.search(fuente), fuente)
    if tipo == "raw_string":
        return Palabra(fuente[1:-1], True, fuente[1:-1])
    if tipo == "ansi_c_string":
        texto = _ansi(fuente[2:-1])
        return Palabra(texto, True, texto)
    if tipo == "string":
        if all(hijo.type == "string_content" for hijo in nodo.named_children):
            return Palabra(_entre_comillas_dobles(fuente[1:-1]), True, fuente[1:-1])
        return Palabra(fuente[1:-1], False, fuente[1:-1])
    if tipo == "concatenation":
        partes = [_valor(hijo, datos) for hijo in nodo.named_children]
        texto = "".join(parte.texto for parte in partes)
        literal = all(parte.literal for parte in partes) and not _BRACE.search(texto)
        crudo = "".join(parte.crudo or parte.texto for parte in partes)
        return Palabra(texto, literal, crudo)
    return Palabra(fuente, False, fuente)


def _nombre_programa(valor: str) -> str:
    """El programa sin ruta (con `/` o `\\`) ni extensión `.exe`."""
    base = valor.replace("\\", "/").rsplit("/", 1)[-1] or valor
    if base.lower().endswith(".exe"):
        base = base[: -len(".exe")]
    return base


def _palabras(comando: ShellCommand, datos: bytes) -> tuple[Palabra, ...]:
    """Las palabras del comando, con las que la gramática parte pegadas de nuevo.

    Dos nodos sin hueco entre ellos son una sola palabra escrita: la gramática
    parte `$HOME\\.config` (una ruta de PowerShell) en `$HOME` y `\\.config`.
    """
    palabras: list[Palabra] = []
    fin_anterior = -1
    for palabra in comando.words:
        valor = _valor(palabra.node, datos)
        if palabras and fin_anterior == palabra.node.start_byte:
            anterior = palabras[-1]
            valor = Palabra(
                anterior.texto + valor.texto,
                anterior.literal and valor.literal,
                (anterior.crudo or anterior.texto) + (valor.crudo or valor.texto),
            )
            palabras[-1] = valor
        else:
            palabras.append(valor)
        fin_anterior = palabra.node.end_byte
    return tuple(palabras)


def _invocacion(
    comando: ShellCommand, datos: bytes, programa: ShellProgram
) -> Invocacion | None:
    if comando.name is None:
        return None
    nodo = comando.name.node
    # A name written after a redirection (`0<f rm x`) is a bare word of the tree.
    hijos = nodo.named_children if nodo.type == "command_name" else [nodo]
    nombre = _valor(hijos[0], datos) if len(hijos) == 1 else None
    palabras = _palabras(comando, datos)
    nombre_programa = (
        _nombre_programa(nombre.texto) if nombre and nombre.literal else None
    )
    return Invocacion(nombre_programa, palabras, node_text(programa, comando.node))


def _script_powershell(palabras: tuple[Palabra, ...]) -> tuple[str | None, bool]:
    """`(guion, ilegible)` de `pwsh -Command …` o `-EncodedCommand …`."""
    for indice, palabra in enumerate(palabras):
        opcion = palabra.texto.lower()
        if len(opcion) < 2 or not opcion.startswith("-"):
            continue
        resto = palabras[indice + 1 :]
        if "-command".startswith(opcion):
            return " ".join(p.texto for p in resto), False
        if "-encodedcommand".startswith(opcion) and resto:
            try:
                crudo = base64.b64decode(resto[0].texto, validate=True)
                return crudo.decode("utf-16-le"), False
            except binascii.Error, UnicodeDecodeError, ValueError:
                return None, True
    return None, False


def _script_cmd(palabras: tuple[Palabra, ...]) -> str | None:
    for indice, palabra in enumerate(palabras):
        if palabra.texto.lower() in ("/c", "/k", "/r"):
            resto = " ".join(p.texto for p in palabras[indice + 1 :])
            if len(resto) > 1 and resto[0] == '"' and resto[-1] == '"':
                resto = resto[1:-1]
            return resto
    return None


def _pelar(nombre: str, palabras: tuple[Palabra, ...]) -> _Hijo | None:
    """El comando que envuelve `nombre` (`sudo -u x rm y` → `rm y`), si se ve."""
    con_valor, posicionales = _ENVOLTORIOS[nombre]
    i = 0
    while i < len(palabras):
        texto = palabras[i].texto
        if nombre == "env" and texto in ("-S", "--split-string"):
            if i + 1 < len(palabras):
                return _Hijo(script=palabras[i + 1].texto)
            return None
        if texto == "--":
            i += 1
            break
        if texto.startswith("-") and len(texto) > 1:
            i += 2 if texto in con_valor else 1
            continue
        if nombre in _CON_ASIGNACIONES and _ASIGNACION.match(texto):
            i += 1
            continue
        break
    i += posicionales
    if i >= len(palabras):
        return None
    resto = palabras[i + 1 :]
    if nombre == "xargs":
        resto = (*resto, Palabra("{}", True))
    return _Hijo(programa=palabras[i], palabras=resto)


def _exec_de_find(palabras: tuple[Palabra, ...]) -> list[_Hijo]:
    hijos: list[_Hijo] = []
    i = 0
    while i < len(palabras):
        if palabras[i].texto in _EXEC_DE_FIND:
            fin = i + 1
            while fin < len(palabras) and palabras[fin].texto not in (";", "+"):
                fin += 1
            if fin > i + 1:
                hijos.append(
                    _Hijo(programa=palabras[i + 1], palabras=palabras[i + 2 : fin])
                )
            i = fin
        i += 1
    return hijos


def comandos_de_find(palabras: tuple[Palabra, ...]) -> tuple[Invocacion, ...]:
    """Los comandos que `find` lanza con `-exec`, `-execdir`, `-ok` y `-okdir`."""
    return tuple(
        _invocacion_de_hijo(hijo)
        for hijo in _exec_de_find(palabras)
        if hijo.programa is not None
    )


def raices_de_find(palabras: tuple[Palabra, ...]) -> tuple[Palabra, ...]:
    """Dónde busca `find`: las rutas antes de la primera expresión (`.` si no hay)."""
    i = 0
    while i < len(palabras):
        texto = palabras[i].texto
        if texto in ("-H", "-L", "-P") or texto.startswith("-O"):
            i += 1
        elif texto == "-D":
            i += 2
        else:
            break
    raices: list[Palabra] = []
    while i < len(palabras):
        texto = palabras[i].texto
        if texto.startswith("-") or texto in ("(", ")", "!", ","):
            break
        raices.append(palabras[i])
        i += 1
    return tuple(raices) if raices else (Palabra(".", True),)


def _find(palabras: tuple[Palabra, ...]) -> list[_Hijo]:
    """Lo que `find` lanza: sus `-exec` y, con `-delete`, un `rm -r` de sus raíces.

    `find prod -delete` borra igual que `rm -r prod`: verlo así hace que una regla
    `rm *` deny lo niegue también (P-091).
    """
    hijos = _exec_de_find(palabras)
    if any(palabra.texto == "-delete" for palabra in palabras):
        rm = Palabra("rm", True)
        raices = raices_de_find(palabras)
        hijos.append(_Hijo(programa=rm, palabras=(Palabra("-r", True), *raices)))
    return hijos


def _hijos(invocacion: Invocacion, acumulado: _Acumulado) -> list[_Hijo]:
    """Lo que el comando lanza por dentro, y deja `dinamico` si no se puede leer."""
    programa = invocacion.programa.lower() if invocacion.programa else None
    palabras = invocacion.palabras
    if programa in _SHELLS:
        for indice, palabra in enumerate(palabras):
            if _CLUSTER_C.fullmatch(palabra.texto):
                if indice + 1 < len(palabras):
                    return [_Hijo(script=palabras[indice + 1].texto)]
                break
        return []
    if programa == "eval":
        return [_Hijo(script=" ".join(p.texto for p in palabras))] if palabras else []
    if programa in _POWERSHELL:
        script, ilegible = _script_powershell(palabras)
        acumulado.dinamico = acumulado.dinamico or ilegible
        return [_Hijo(script=script)] if script is not None else []
    if programa == "cmd":
        script = _script_cmd(palabras)
        return [_Hijo(script=script)] if script is not None else []
    if programa in _ENVOLTORIOS:
        hijo = _pelar(programa, palabras)
        return [hijo] if hijo is not None else []
    if programa == "find":
        return _find(palabras)
    return []


def _invocacion_de_hijo(hijo: _Hijo) -> Invocacion:
    """El comando simple que un envoltorio o un `-exec` lanza (`hijo.programa` existe)."""
    programa = hijo.programa
    if programa is None:
        raise ValueError("el hijo no es un comando")
    nombre = _nombre_programa(programa.texto) if programa.literal else None
    texto = " ".join([programa.texto, *(p.texto for p in hijo.palabras)])
    return Invocacion(nombre, hijo.palabras, texto)


def _procesar(invocacion: Invocacion, acumulado: _Acumulado, profundidad: int) -> None:
    acumulado.invocaciones.append(invocacion)
    if invocacion.programa is None:
        acumulado.dinamico = True
        return
    hijos = _hijos(invocacion, acumulado)
    if hijos and profundidad >= PROFUNDIDAD_MAXIMA:
        acumulado.dinamico = True
        return
    for hijo in hijos:
        if hijo.script is not None:
            _analizar(hijo.script, acumulado, profundidad + 1)
            continue
        if hijo.programa is None:
            continue
        _procesar(_invocacion_de_hijo(hijo), acumulado, profundidad + 1)


def _redirecciones(raiz: Node, datos: bytes, acumulado: _Acumulado) -> None:
    pila = [raiz]
    while pila:
        nodo = pila.pop()
        pila.extend(reversed(nodo.children))
        if nodo.type != "file_redirect":
            continue
        operador = next(
            (
                datos[hijo.start_byte : hijo.end_byte].decode()
                for hijo in nodo.children
                if not hijo.is_named
            ),
            "",
        )
        destino = nodo.child_by_field_name("destination")
        if destino is None:
            continue
        palabra = _valor(destino, datos)
        if operador in ("<", "<>"):
            acumulado.lecturas.append(palabra)
        if operador in (">", ">>", ">|", "&>", "&>>", "<>"):
            acumulado.escrituras.append(palabra)
        elif operador == ">&" and not palabra.texto.isdigit() and palabra.texto != "-":
            # `2>&1` copia un descriptor; `>& fichero` escribe el fichero.
            acumulado.escrituras.append(palabra)


def _analizar(guion: str, acumulado: _Acumulado, profundidad: int) -> None:
    try:
        programa = parse_shell_program(guion)
    except UnicodeEncodeError:
        acumulado.dinamico = True
        return
    datos = programa.source_bytes
    if programa.parse_result.has_error:
        acumulado.dinamico = True
    for comando in iter_commands(programa):
        invocacion = _invocacion(comando, datos, programa)
        if invocacion is not None:
            _procesar(invocacion, acumulado, profundidad)
    _redirecciones(programa.parse_result.tree.root_node, datos, acumulado)


def analizar_guion(guion: str) -> Analisis:
    """Lo que `guion` lanza, leído sin ejecutarlo (ver el docstring del módulo).

    No lanza: lo que no se puede leer (texto que no codifica, guiones demasiado
    anidados, `-EncodedCommand` que no decodifica) deja `dinamico` en True.
    """
    acumulado = _Acumulado()
    _analizar(guion, acumulado, 0)
    return Analisis(
        invocaciones=tuple(acumulado.invocaciones),
        lecturas=tuple(acumulado.lecturas),
        escrituras=tuple(acumulado.escrituras),
        dinamico=acumulado.dinamico,
    )
