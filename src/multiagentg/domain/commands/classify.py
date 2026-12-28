"""Clasificar un comando de shell sin ejecutarlo: LOW, HIGH o UNKNOWN.

Sin la regla, la vista describe y nadie decide. No se baja a los scripts
anidados de `sh -c '…'`, así que todo lo que no se puede leer por entero cae a
UNKNOWN — que es la respuesta segura: con la política por defecto del dominio
(``ConfirmRisky``, ``confirm_unknown=True``), UNKNOWN pide confirmación. El
modo `automatico` apaga ese interruptor y solo pregunta por lo HIGH.

Tres respuestas, ninguna a medias:

- ``LOW`` solo para el caso estrecho y comprobable por completo: un único
  comando, colgando él solo de la raíz del programa (ni lista, ni tubería,
  ni subshell, ni redirección, que dejarían estructura fuera), con el verbo
  escrito tal cual —sin ruta— y en la lista de solo lectura, sin asignaciones
  y con todas las palabras legibles — la vista marca como opacas las
  expansiones, los comodines y las comillas, porque su valor solo se sabe
  ejecutando. Un verbo escrito como ruta (`./cat`, `/bin/cat`) no es el
  binario del sistema de ese nombre, sino el programa que el llamador puso en
  esa ruta: no entra en la lista, así que no es LOW.
- ``HIGH`` para la forma destructiva clásica, y solo cuando se puede jurar:
  el verbo se resuelve a ``rm`` (por basename, aunque venga con ruta) y el
  borrado recursivo y forzado llega por banderas legibles (``-rf``,
  ``-r -f``, ``-Rf``, ``--recursive --force`` y mezclas). Si en ese comando
  hay una palabra opaca o un nodo de error, no juramos HIGH: UNKNOWN.
- ``UNKNOWN`` para todo lo demás: comandos compuestos (``a && b``,
  ``a | b``, ``(a)``), palabras opacas (``$VAR``, ``$(…)``, ``*``), texto
  que no parsea limpio y entrada que ni siquiera codifica en UTF-8. Bajar a
  los scripts anidados queda para un trabajo posterior; mientras tanto,
  `sh -c '…'` es UNKNOWN.
"""

from multiagentg.domain.commands.views import (
    ShellCommand,
    ShellProgram,
    command_basename,
    is_long_flag,
    iter_commands,
    parse_shell_program,
    split_short_flags,
)
from multiagentg.domain.risk import SecurityRisk

__all__ = ["classify_command"]

#: Verbos cuyo único efecto es leer y enseñar: ninguna bandera suya escribe
#: en disco ni ejecuta operandos (``find``, con ``-exec``, no entra). Son
#: nombres, no rutas: se comparan con el verbo tal como lo escribió el
#: llamador (``command_basename`` resolvería `./cat` a `cat`).
_SAFE_BASENAMES = frozenset({"cat", "echo", "head", "ls", "pwd", "tail", "wc"})

#: Caracteres de opción corta con los que `rm` borra recursivo y forzado.
_RECURSIVE_SHORT = frozenset({"r", "R"})
_FORCE_SHORT = frozenset({"f"})

_RM_BASENAME = "rm"


def classify_command(command: str) -> SecurityRisk:
    """El riesgo de despachar ``command``, sin ejecutarlo.

    Args:
        command: El comando tal cual llegó; no se normaliza ni se reescribe.

    Returns:
        ``SecurityRisk.LOW`` solo en el caso estrecho (ver el docstring del
        módulo), ``SecurityRisk.HIGH`` para el borrado recursivo forzado y
        legible, y ``SecurityRisk.UNKNOWN`` para todo lo que no se puede
        jurar. No lanza: la entrada indescifrable también es UNKNOWN.
    """
    try:
        program = parse_shell_program(command)
    except UnicodeEncodeError:
        return SecurityRisk.UNKNOWN

    if program.parse_result.has_error:
        return SecurityRisk.UNKNOWN

    commands = tuple(iter_commands(program))
    if any(_is_force_delete(candidate) for candidate in commands):
        return SecurityRisk.HIGH
    if len(commands) != 1:
        return SecurityRisk.UNKNOWN
    return _classify_single(program, commands[0])


#: Separadores de una ruta escrita en forma POSIX o de Windows. Un verbo que
#: lleva uno no se escribió como nombre (`./cat`, `/bin/cat`,
#: `..\..\Windows\System32\cmd.exe`).
_PATH_SEPARATORS = ("/", "\\")


def _verb_as_written(command: ShellCommand) -> str | None:
    """The verb exactly as the caller wrote it, or None if it cannot be read.

    `command_basename` resolves the name to its last component and, with that,
    `./cat` becomes `cat`. Nothing is resolved here: the command is judged as
    written, not as a system binary it may not be.
    """
    if command.name is None or command.name.opaque:
        return None
    return command.name.text


def _is_path_written(verb: str) -> bool:
    """Whether the verb was written as a path instead of as a name."""
    return any(separator in verb for separator in _PATH_SEPARATORS)


def _classify_single(program: ShellProgram, command: ShellCommand) -> SecurityRisk:
    """LOW cuando el único comando del programa es legible por entero."""
    root_children = program.parse_result.tree.root_node.named_children
    if len(root_children) != 1 or root_children[0].type != "command":
        return SecurityRisk.UNKNOWN
    if command.has_error or command.name is None or command.assignments:
        return SecurityRisk.UNKNOWN
    if any(word.opaque for word in command.words):
        return SecurityRisk.UNKNOWN
    verb = _verb_as_written(command)
    if verb is None or _is_path_written(verb) or verb not in _SAFE_BASENAMES:
        return SecurityRisk.UNKNOWN
    return SecurityRisk.LOW


def _is_force_delete(command: ShellCommand) -> bool:
    """HIGH jurado: `rm` resuelto con recursivo y forzado, todo legible.

    Here the basename is kept on purpose (PC-07): a `/bin/cat` written as a path
    is not the safe verb it looks like, but a `/bin/rm` written as a path is not
    a non-destructive program either. Collapsing towards the destructive verb
    only ever asks more; collapsing towards the safe verb is what let a
    `./cat .env` through as LOW, so only that side stops collapsing.
    """
    if command.has_error or command_basename(command) != _RM_BASENAME:
        return False

    recursive = False
    force = False
    for word in command.words:
        if word.opaque:
            return False
        short = split_short_flags(word.text)
        if short:
            recursive = recursive or bool(short & _RECURSIVE_SHORT)
            force = force or bool(short & _FORCE_SHORT)
        elif is_long_flag(word.text, "recursive"):
            recursive = True
        elif is_long_flag(word.text, "force"):
            force = True
    return recursive and force
