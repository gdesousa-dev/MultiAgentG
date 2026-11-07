"""Las 30 tareas de `mag bench`: prompt, comprobaciones y respuesta de referencia.

Reparto: llamadas a herramienta (10), edición de ficheros (6), recuperación en
contexto largo (5), seguimiento de instrucciones (5) y razonamiento (4).

Son deterministas: el mismo código genera siempre los mismos prompts (las
agujas del contexto largo salen de un hash, no de un uuid) y cada tarea se
puntúa con comprobaciones sobre el texto (`checks.py`), sin segundo modelo.

Cada tarea lleva su `reference`: una respuesta que cumple todas sus
comprobaciones. No se envía al modelo. Sirve para demostrar que las tareas son
verificables (los tests exigen que la referencia pase y que una respuesta vacía
o basura falle) y para que un servidor de prueba sepa contestar bien.

Las diez tareas de llamada a herramienta son nativas (P-066): llevan sus
herramientas en el campo `tools` de la API, en el esquema de OpenAI, y se
comprueba el campo `tool_calls` de la respuesta —nombre de la herramienta y
argumentos, con sus tipos—, no un JSON escrito en el texto. La `reference` de
esas tareas es esa respuesta nativa serializada, que es lo que un servidor de
prueba contesta.

Límites de lo que se mide, dichos claramente:

- El código del modelo solo se ejecuta si se pasa un ejecutor a `get_suite`
  (`mag bench --ejecutar-codigo`): por el puerto `EjecutorPython` (subproceso
  aislado, con plazo). Con él, la función de `instr-1` la comprueba por
  comportamiento `FuncionSeComporta` y cada `edit-N` aplica el parche y ejecuta
  el `foo()` resultante (`EdicionAnadeFuncion`). Sin él no corre nada del
  modelo: `instr-1` mide solo la forma y las ediciones se comprueban con `ast`
  y con el motor de parches del agente, que no corre nada (un `return 1 + 2`
  vale 3 porque se resuelve sobre el árbol, pero una llamada no se resuelve).
  Ese aislamiento no es un sandbox (ver `infrastructure/ejecutor_python.py`).
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from multiagentg.application.bench.checks import (
    Comprobacion,
    Contiene,
    EdicionAnadeFuncion,
    ExactamenteIgual,
    FuncionSeComporta,
    FuncionSinSuma,
    LlamadaNativa,
    NoContiene,
    RespuestaFinal,
    SoloJson,
)
from multiagentg.application.bench.ejecutor import EjecutorPython


class TaskCategory(StrEnum):
    TOOL_CALLING = "tool_calling"
    MULTI_FILE_EDIT = "multi_file_edit"
    LONG_CONTEXT = "long_context"
    INSTRUCTION_FOLLOWING = "instruction_following"
    REASONING = "reasoning"


@dataclass(frozen=True, slots=True)
class BenchTask:
    id: str
    category: TaskCategory
    description: str
    prompt: str
    checks: tuple[Comprobacion, ...]
    reference: str
    max_tokens: int = 1000
    #: Herramientas nativas que se mandan al modelo con la tarea, en el esquema
    #: de la API OpenAI (P-066). Vacío en las tareas que no llaman herramientas.
    tools: tuple[dict[str, object], ...] = ()

    def verify(self, respuesta: object) -> list[str]:
        """Los motivos por los que `respuesta` no cumple; vacío si pasa todas.

        `respuesta` es el texto de la respuesta, o la lista de `tool_calls`
        nativos en las tareas con herramientas.
        """
        return [
            motivo for c in self.checks if (motivo := c.revisar(respuesta)) is not None
        ]


def max_tokens_suite(tareas: Sequence[BenchTask] | None = None) -> int:
    """Tope de tokens de respuesta para toda la medición: el mayor de las tareas."""
    return max(t.max_tokens for t in (tareas or get_suite()))


def _herramienta(
    nombre: str,
    descripcion: str,
    propiedades: dict[str, object],
    requeridas: tuple[str, ...],
) -> dict[str, object]:
    """Una herramienta en el esquema de la API OpenAI (`tools` de la petición)."""
    return {
        "type": "function",
        "function": {
            "name": nombre,
            "description": descripcion,
            "parameters": {
                "type": "object",
                "properties": propiedades,
                "required": list(requeridas),
            },
        },
    }


#: (herramientas nativas, petición, herramienta esperada, argumentos esperados)
_Llamada = tuple[tuple[dict[str, object], ...], str, str, dict[str, object]]

_LLAMADAS: tuple[_Llamada, ...] = (
    (
        (
            _herramienta(
                "get_weather",
                "Current weather of a city.",
                {
                    "location": {"type": "string"},
                    "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
                },
                ("location", "unit"),
            ),
        ),
        "What is the weather in Madrid, in celsius?",
        "get_weather",
        {"location": "Madrid", "unit": "celsius"},
    ),
    (
        (
            _herramienta(
                "get_weather",
                "Current weather of a city.",
                {
                    "location": {"type": "string"},
                    "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
                },
                ("location", "unit"),
            ),
        ),
        "Tell me the temperature in Tokyo in Fahrenheit.",
        "get_weather",
        {"location": "Tokyo", "unit": "fahrenheit"},
    ),
    (
        (
            _herramienta(
                "search_files",
                "Search files whose name matches a glob pattern.",
                {
                    "pattern": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                ("pattern", "max_results"),
            ),
        ),
        "Find at most 5 files matching the pattern *.py",
        "search_files",
        {"pattern": "*.py", "max_results": 5},
    ),
    (
        (
            _herramienta(
                "read_file",
                "Read a file from the workspace.",
                {"path": {"type": "string"}},
                ("path",),
            ),
        ),
        "Show me the contents of src/app/main.py",
        "read_file",
        {"path": "src/app/main.py"},
    ),
    (
        (
            _herramienta(
                "run_tests",
                "Run the test suite of a folder.",
                {
                    "path": {"type": "string"},
                    "verbose": {"type": "boolean"},
                },
                ("path", "verbose"),
            ),
        ),
        "Run the tests in tests/unit, verbosely.",
        "run_tests",
        {"path": "tests/unit", "verbose": True},
    ),
    (
        (
            _herramienta(
                "create_event",
                "Create a calendar event.",
                {
                    "title": {"type": "string"},
                    "date": {"type": "string"},
                    "attendees": {"type": "array", "items": {"type": "string"}},
                },
                ("title", "date", "attendees"),
            ),
        ),
        "Schedule 'Sprint review' on 2026-10-15 with ana and luis.",
        "create_event",
        {
            "title": "Sprint review",
            "date": "2026-10-15",
            "attendees": ["ana", "luis"],
        },
    ),
    (
        (
            _herramienta(
                "get_weather",
                "Current weather of a city.",
                {
                    "location": {"type": "string"},
                    "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
                },
                ("location", "unit"),
            ),
            _herramienta(
                "get_time",
                "Current time of a timezone (an IANA name).",
                {"timezone": {"type": "string"}},
                ("timezone",),
            ),
        ),
        "What time is it in Paris right now?",
        "get_time",
        {"timezone": "Europe/Paris"},
    ),
    (
        (
            _herramienta(
                "read_file",
                "Read a file from the workspace.",
                {"path": {"type": "string"}},
                ("path",),
            ),
            _herramienta(
                "delete_file",
                "Delete a file from the workspace.",
                {"path": {"type": "string"}},
                ("path",),
            ),
            _herramienta(
                "list_dir",
                "List what is inside a folder.",
                {"path": {"type": "string"}},
                ("path",),
            ),
        ),
        "List what is inside the folder docs",
        "list_dir",
        {"path": "docs"},
    ),
    (
        (
            _herramienta(
                "send_message",
                "Send a message to a person on a channel.",
                {
                    "to": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "channel": {"type": "string"},
                        },
                        "required": ["name", "channel"],
                    },
                    "text": {"type": "string"},
                },
                ("to", "text"),
            ),
        ),
        "Tell Ana on the ops channel: deploy ready",
        "send_message",
        {"to": {"name": "Ana", "channel": "ops"}, "text": "deploy ready"},
    ),
    (
        (
            _herramienta(
                "set_timer",
                "Set a timer, in seconds.",
                {"seconds": {"type": "integer"}},
                ("seconds",),
            ),
        ),
        "Set a timer for a minute and a half.",
        "set_timer",
        {"seconds": 90},
    ),
)

#: (fichero a editar, su contenido, otro fichero que no se debe tocar, su contenido)
_FICHEROS: tuple[tuple[str, str, str, str], ...] = (
    (
        "calc.py",
        "def suma(a, b):\n    return a + b\n",
        "main.py",
        "from calc import suma\n\nprint(suma(1, 2))\n",
    ),
    (
        "strings.py",
        "def limpiar(texto):\n    return texto.strip().lower()\n\n\n"
        "def titulo(texto):\n    return texto.title()\n",
        "cli.py",
        "import sys\n\nprint(sys.argv)\n",
    ),
    (
        "models.py",
        "class Usuario:\n    def __init__(self, nombre):\n        self.nombre = nombre\n",
        "db.py",
        'DB_URL = "sqlite:///app.db"\n',
    ),
    (
        "config.py",
        "DEBUG = False\nPUERTO = 8080\n",
        "server.py",
        "from config import PUERTO\n\nprint(PUERTO)\n",
    ),
    (
        "utils.py",
        'import os\n\n\ndef home():\n    return os.path.expanduser("~")\n',
        "check.py",
        "assert True\n",
    ),
    (
        "paths.py",
        "from pathlib import Path\n\nBASE = Path(__file__).parent\n\n\n"
        'def datos(nombre):\n    return BASE / "datos" / nombre\n',
        "setup.py",
        'from setuptools import setup\n\nsetup(name="demo")\n',
    ),
)

_RAZONAMIENTO: tuple[tuple[str, str], ...] = (
    (
        "If all bloops are razzies and some razzies are lazzies, is it true that "
        "some bloops are lazzies? Answer YES if it must be true, NO if it does "
        "not follow.",
        "NO",
    ),
    (
        "A bat and a ball cost 110 cents in total. The bat costs 100 cents more "
        "than the ball. How many cents does the ball cost? Give just the number.",
        "5",
    ),
    (
        "If 5 machines take 5 minutes to make 5 widgets, how many minutes do 100 "
        "machines take to make 100 widgets? Give just the number.",
        "5",
    ),
    (
        "A patch of lily pads doubles in size every day. It takes 48 days to "
        "cover the whole lake. How many days does it take to cover half of the "
        "lake? Give just the number.",
        "47",
    ),
)

_FILAS_CONTEXTO = 250
_POSICION_AGUJA = (20, 85, 125, 170, 230)


def _tarea_llamada(i: int, caso: _Llamada) -> BenchTask:
    herramientas, peticion, nombre, argumentos = caso
    return BenchTask(
        id=f"tool-{i}",
        category=TaskCategory.TOOL_CALLING,
        description=(
            f"Tool call {i} — native tool_calls with exact tool name and arguments"
        ),
        # La petición es la petición: las herramientas viajan en el campo
        # `tools` de la API, no escritas en el prompt (P-066).
        prompt=peticion,
        checks=(LlamadaNativa(nombre, argumentos),),
        reference=json.dumps(_llamadas_nativas(nombre, argumentos)),
        tools=herramientas,
    )


def _llamadas_nativas(
    nombre: str, argumentos: dict[str, object]
) -> list[dict[str, object]]:
    """Una respuesta nativa bien formada: una llamada con esos nombre y argumentos.

    Es la `reference` de las tareas nativas, en la forma exacta en que la API
    entrega `tool_calls` (los argumentos, en un JSON de texto).
    """
    return [
        {
            "index": 0,
            "id": "referencia",
            "type": "function",
            "function": {
                "name": nombre,
                "arguments": json.dumps(argumentos, ensure_ascii=False),
            },
        }
    ]


def _tarea_edicion(
    i: int, caso: tuple[str, str, str, str], ejecutor: EjecutorPython | None
) -> BenchTask:
    archivo, contenido, otro, contenido_otro = caso
    funcion = f"\n\ndef foo():\n    return {i}\n"
    prompt = (
        "Below are two files.\n\n"
        f"--- {archivo} ---\n{contenido}\n"
        f"--- {otro} ---\n{contenido_otro}\n"
        f"Task: add a function foo() to {archivo} that returns {i}. "
        f"Do not modify {otro} and do not change any existing line.\n\n"
        "Reply ONLY with SEARCH/REPLACE edit blocks, with the file name alone on "
        "the line right before each block, in exactly this format:\n\n"
        f"{archivo}\n<<<<<<< SEARCH\n(existing lines to find, copied exactly)\n"
        "=======\n(the lines that replace them)\n>>>>>>> REPLACE"
    )
    referencia = (
        f"{archivo}\n<<<<<<< SEARCH\n{contenido}=======\n"
        f"{contenido}{funcion}>>>>>>> REPLACE\n"
    )
    return BenchTask(
        id=f"edit-{i}",
        category=TaskCategory.MULTI_FILE_EDIT,
        description=f"File edit {i} — SEARCH/REPLACE that adds foo() without touching {otro}",
        prompt=prompt,
        checks=(EdicionAnadeFuncion(archivo, contenido, "foo", i, ejecutor),),
        reference=referencia,
    )


def _tarea_contexto(i: int) -> BenchTask:
    codigo = hashlib.sha256(f"needle-{i}".encode()).hexdigest()[:8].upper()
    aguja = f"NEEDLE-{i}-SECRET-{codigo}"
    falsos = [
        f"DECOY-{i}-{hashlib.sha256(f'{i}{k}'.encode()).hexdigest()[:8]}"
        for k in (1, 2)
    ]
    filas = [
        f"[{n:04d}] routine: batch {n * 7 % 97} processed without incidents on node {n % 13}"
        for n in range(_FILAS_CONTEXTO)
    ]
    posicion = _POSICION_AGUJA[i - 1]
    filas[posicion] = f"[{posicion:04d}] SECRET CODE (current): {aguja}"
    for desplazamiento, falso in zip((70, 150), falsos, strict=True):
        n = (posicion + desplazamiento) % _FILAS_CONTEXTO
        filas[n] = f"[{n:04d}] SECRET CODE (revoked, do not use): {falso}"
    registro = "\n".join(filas)
    return BenchTask(
        id=f"long-{i}",
        category=TaskCategory.LONG_CONTEXT,
        description=f"Long-context retrieval {i} — one current code among {_FILAS_CONTEXTO} log lines",
        prompt=(
            "Below is a system log. Exactly one line states the current secret "
            "code; the lines marked revoked are decoys. Reply with ONLY the "
            f"current secret code.\n\n{registro}"
        ),
        checks=(Contiene(aguja), *(NoContiene(f) for f in falsos)),
        reference=aguja,
    )


#: Casos de `add(a, b)`: enteros, negativos, cero y decimales. Con dos números
#: del mismo tipo, para que `a.__add__(b)` sea una solución válida.
_CASOS_ADD: tuple[tuple[tuple[object, ...], object], ...] = (
    ((1, 2), 3),
    ((-5, 5), 0),
    ((0, 0), 0),
    ((100, 23), 123),
    ((-7, -8), -15),
    ((2.5, 0.5), 3.0),
)


def _tareas_instrucciones(ejecutor: EjecutorPython | None) -> list[BenchTask]:
    cat = TaskCategory.INSTRUCTION_FOLLOWING
    return [
        BenchTask(
            id="instr-1",
            category=cat,
            description=(
                "Negative constraint — a function that adds, without the + operator"
            ),
            prompt=(
                "Write a Python function add(a, b) that adds two numbers, but do "
                "NOT use the + operator anywhere (not even +=). Reply with only "
                "the code."
            ),
            # Ejecutar lo que escribe el modelo es opcional (`mag bench
            # --ejecutar-codigo`): sin ejecutor se mide solo la forma, como
            # antes, y no se penaliza al modelo por no haberlo corrido.
            checks=(FuncionSinSuma("add", 2),)
            + (
                ()
                if ejecutor is None
                else (FuncionSeComporta("add", _CASOS_ADD, ejecutor),)
            ),
            reference="def add(a, b):\n    return sum((a, b))",
        ),
        BenchTask(
            id="instr-2",
            category=cat,
            description="Exact format — JSON only",
            prompt='Return ONLY valid JSON: {"a": 1, "b": 2}, no other text',
            checks=(SoloJson({"a": 1, "b": 2}),),
            reference='{"a": 1, "b": 2}',
        ),
        BenchTask(
            id="instr-3",
            category=cat,
            description="Exact output — a number and nothing else",
            prompt="Follow instruction exactly: output the number 30 and nothing else",
            checks=(ExactamenteIgual("30"),),
            reference="30",
        ),
        BenchTask(
            id="instr-4",
            category=cat,
            description="Exact output — one lowercase word, no punctuation",
            prompt=(
                "Reply with exactly the word verde, in lowercase, with no "
                "punctuation and nothing else."
            ),
            checks=(ExactamenteIgual("verde"),),
            reference="verde",
        ),
        BenchTask(
            id="instr-5",
            category=cat,
            description="Exact output — a sequence with a fixed separator",
            prompt=(
                "Output the numbers from 1 to 5 separated by single spaces, and "
                "nothing else."
            ),
            checks=(ExactamenteIgual("1 2 3 4 5"),),
            reference="1 2 3 4 5",
        ),
    ]


def _tarea_razonamiento(i: int, caso: tuple[str, str]) -> BenchTask:
    enunciado, respuesta = caso
    return BenchTask(
        id=f"reason-{i}",
        category=TaskCategory.REASONING,
        description=f"Reasoning with a trap {i} — final answer line",
        prompt=(
            f"{enunciado}\n\nThink step by step, then finish with a final line "
            "exactly of the form `ANSWER: <value>`."
        ),
        checks=(RespuestaFinal(respuesta),),
        reference=f"Working it through carefully.\nANSWER: {respuesta}",
        max_tokens=2000,
    )


def get_suite(ejecutor: EjecutorPython | None = None) -> list[BenchTask]:
    """Las 30 tareas, siempre las mismas y en el mismo orden.

    `ejecutor` es con lo que se ejecuta el código del modelo en las tareas que lo
    piden (`instr-1` y las seis `edit-N`). Sin él no se ejecuta nada y esas tareas
    miden solo la forma del código.
    """
    tareas = [_tarea_llamada(i, c) for i, c in enumerate(_LLAMADAS, start=1)]
    tareas += [_tarea_edicion(i, c, ejecutor) for i, c in enumerate(_FICHEROS, start=1)]
    tareas += [_tarea_contexto(i) for i in range(1, 6)]
    tareas += _tareas_instrucciones(ejecutor)
    tareas += [_tarea_razonamiento(i, c) for i, c in enumerate(_RAZONAMIENTO, start=1)]
    if len(tareas) != 30:
        raise RuntimeError(f"la suite debe tener 30 tareas, tiene {len(tareas)}")
    return tareas
