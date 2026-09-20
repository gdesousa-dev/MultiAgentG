# Puerta del paquete commands (nuestra): reexporta `shell.py` y `views.py`\n# (cortados de openhands-sdk) y `classify.py` (nuestro). Ver NOTICES.md.\n

"""Clasificar un comando de shell sin ejecutarlo: LOW, HIGH o UNKNOWN.

El agente propone comandos y antes de despachar uno hay que saber qué pide.
Aquí el comando se parsea con la gramática de bash (tree-sitter, sin
ejecutar nada), se mira como una estructura — verbos, palabras, tuberías,
envoltorios — y se decide su riesgo con la escala del dominio.

Tres piezas y sus orígenes:

- `shell.py`: el punto de entrada de parseo (`parse` + `ParseResult`),
  cortado de openhands-sdk (module C7).
- `views.py`: la vista estructural (programas, comandos, tuberías y
  palabras, con su marca de opacidad y de parseo incierto), cortada del
  mismo componente.
- `classify.py`: la regla LOW/HIGH/UNKNOWN, nuestra. Con la política por
  defecto del dominio (`ConfirmRisky`), LOW pasa de largo y todo lo demás
  pregunta: HIGH porque el daño se ve, UNKNOWN porque no se puede jurar
  que no lo hay.
"""

from multiagentg.domain.commands.classify import classify_command
from multiagentg.domain.commands.shell import ParseResult, parse
from multiagentg.domain.commands.views import (
    ShellCommand,
    ShellPipeline,
    ShellProgram,
    ShellWord,
    command_basename,
    is_long_flag,
    iter_commands,
    iter_pipelines,
    node_text,
    parse_shell_program,
    split_key_value_word,
    split_short_flags,
    view_shell_program,
)

__all__ = [
    "ParseResult",
    "ShellCommand",
    "ShellPipeline",
    "ShellProgram",
    "ShellWord",
    "classify_command",
    "command_basename",
    "is_long_flag",
    "iter_commands",
    "iter_pipelines",
    "node_text",
    "parse",
    "parse_shell_program",
    "split_key_value_word",
    "split_short_flags",
    "view_shell_program",
]
