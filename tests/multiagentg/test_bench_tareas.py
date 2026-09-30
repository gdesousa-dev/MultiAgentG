"""Las 30 tareas de `mag bench` son verificables (P-031).

Una tarea verificable cumple tres cosas: su respuesta de referencia pasa sus
comprobaciones, una respuesta vacía o de relleno no pasa ninguna, y las
comprobaciones miran lo que dicen mirar (tipos, ficheros, líneas conservadas).
Con el bench anterior, que daba 1,0 a todo, nada de esto se podía afirmar.
"""

import json

import pytest

from multiagentg.application.bench import get_suite
from multiagentg.application.bench.checks import (
    Contiene,
    EdicionAnadeFuncion,
    ExactamenteIgual,
    FuncionSinSuma,
    LlamadaHerramienta,
    NoContiene,
    RespuestaFinal,
    SoloJson,
)
from multiagentg.application.bench.suite import TaskCategory
from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal

EJECUTOR = EjecutorPythonLocal()

RELLENO = ("", "   ", "No lo sé.", "OK", "```\n```", "{}", "ANSWER:")


def test_la_suite_tiene_30_tareas_con_el_reparto_de_siempre() -> None:
    suite = get_suite()
    assert len(suite) == 30
    categorias = [t.category for t in suite]
    assert categorias.count(TaskCategory.TOOL_CALLING) == 10
    assert categorias.count(TaskCategory.MULTI_FILE_EDIT) == 6
    assert categorias.count(TaskCategory.LONG_CONTEXT) == 5
    assert categorias.count(TaskCategory.INSTRUCTION_FOLLOWING) == 5
    assert categorias.count(TaskCategory.REASONING) == 4
    assert len({t.id for t in suite}) == 30


def test_la_suite_es_determinista_hasta_el_ultimo_caracter() -> None:
    assert [(t.id, t.prompt, t.reference) for t in get_suite()] == [
        (t.id, t.prompt, t.reference) for t in get_suite()
    ]


def test_todas_las_tareas_tienen_comprobaciones_y_referencia() -> None:
    for tarea in get_suite():
        assert tarea.checks, tarea.id
        assert tarea.reference.strip(), tarea.id
        assert tarea.max_tokens > 0


@pytest.mark.parametrize("tarea", get_suite(EJECUTOR), ids=lambda t: t.id)
def test_la_referencia_pasa_todas_las_comprobaciones(tarea) -> None:
    assert tarea.verify(tarea.reference) == []


@pytest.mark.parametrize("tarea", get_suite(EJECUTOR), ids=lambda t: t.id)
def test_el_relleno_no_pasa_ninguna_tarea(tarea) -> None:
    for respuesta in RELLENO:
        assert tarea.verify(respuesta), (tarea.id, respuesta)


def test_la_referencia_de_otra_categoria_no_pasa() -> None:
    suite = get_suite(EJECUTOR)
    for tarea in suite:
        for otra in suite:
            if otra.category is not tarea.category:
                assert tarea.verify(otra.reference), (tarea.id, otra.id)


def test_el_contexto_largo_contiene_la_aguja_y_los_falsos() -> None:
    for tarea in (t for t in get_suite() if t.category is TaskCategory.LONG_CONTEXT):
        aguja = tarea.reference
        assert aguja in tarea.prompt
        falsos = [c.texto for c in tarea.checks if isinstance(c, NoContiene)]
        assert len(falsos) == 2
        assert all(s in tarea.prompt and s != aguja for s in falsos)
        assert tarea.verify(f"{aguja} o también {falsos[0]}") != []


def test_contiene_y_exactamente_igual() -> None:
    assert Contiene("ab").revisar("xaby") is None
    assert Contiene("ab").revisar("xy") is not None
    assert NoContiene("ab").revisar("xy") is None
    assert NoContiene("ab").revisar("xaby") is not None
    assert ExactamenteIgual("30").revisar(" 30\n") is None
    assert ExactamenteIgual("30").revisar("30.") is not None
    assert ExactamenteIgual("30").revisar("The answer is 30") is not None


def test_solo_json_no_admite_texto_ni_vallas_alrededor() -> None:
    comprobacion = SoloJson({"a": 1, "b": 2})
    assert comprobacion.revisar('{"b": 2, "a": 1}') is None
    assert comprobacion.revisar('Sure: {"a": 1, "b": 2}') is not None
    assert comprobacion.revisar('```json\n{"a": 1, "b": 2}\n```') is not None
    assert comprobacion.revisar('{"a": 1, "b": 3}') is not None
    assert comprobacion.revisar('{"a": true, "b": 2}') is not None


def test_llamada_a_herramienta_exige_nombre_argumentos_y_tipos() -> None:
    comprobacion = LlamadaHerramienta("run_tests", {"path": "t", "verbose": True})

    def llamada(**cambios):
        datos = {"tool": "run_tests", "arguments": {"path": "t", "verbose": True}}
        datos.update(cambios)
        return json.dumps(datos)

    assert comprobacion.revisar(llamada()) is None
    assert comprobacion.revisar("```json\n" + llamada() + "\n```") is None
    assert comprobacion.revisar("Claro: " + llamada()) is not None
    assert comprobacion.revisar(llamada(tool="read_file")) is not None
    assert comprobacion.revisar(llamada(arguments={"path": "t"})) is not None
    assert (
        comprobacion.revisar(llamada(arguments={"path": "t", "verbose": 1})) is not None
    )
    assert (
        comprobacion.revisar(llamada(arguments={"path": "t", "verbose": "true"}))
        is not None
    )
    assert comprobacion.revisar(llamada(extra=1)) is not None
    assert comprobacion.revisar("[]") is not None


def test_respuesta_final_lee_la_ultima_linea_answer() -> None:
    comprobacion = RespuestaFinal("NO")
    assert comprobacion.revisar("razono...\nANSWER: NO") is None
    assert comprobacion.revisar("razono...\n**ANSWER: no**") is None
    assert comprobacion.revisar("ANSWER: YES\nme equivoqué\nANSWER: NO") is None
    assert comprobacion.revisar("ANSWER: NO\nmejor no:\nANSWER: YES") is not None
    assert comprobacion.revisar("La respuesta es NO") is not None
    assert RespuestaFinal("5").revisar("ANSWER: 5.") is None
    assert RespuestaFinal("5").revisar("ANSWER: 10") is not None
    assert RespuestaFinal("5").revisar("ANSWER: 5 cents") is not None


def test_funcion_sin_suma_mira_la_forma_y_la_restriccion() -> None:
    comprobacion = FuncionSinSuma("add", 2)
    assert comprobacion.revisar("def add(a, b):\n    return sum((a, b))") is None
    assert (
        comprobacion.revisar("```python\ndef add(a, b):\n    return a - -b\n```")
        is None
    )
    assert comprobacion.revisar("def add(a, b):\n    return a + b") is not None
    assert comprobacion.revisar("def add(a, b):\n    a += b\n    return a") is not None
    assert comprobacion.revisar("def add(a):\n    return a") is not None
    assert comprobacion.revisar("def suma(a, b):\n    return a - -b") is not None
    assert comprobacion.revisar("def add(a, b):\n    pass") is not None
    assert comprobacion.revisar("def add(a, b) return") is not None


ARCHIVO = "calc.py"
ORIGINAL = "def suma(a, b):\n    return a + b\n"


def _bloque(fichero: str, buscar: str, poner: str) -> str:
    return f"{fichero}\n<<<<<<< SEARCH\n{buscar}=======\n{poner}>>>>>>> REPLACE\n"


def test_edicion_acepta_un_bloque_que_anade_la_funcion() -> None:
    comprobacion = EdicionAnadeFuncion(ARCHIVO, ORIGINAL, "foo", 3)
    bien = _bloque(ARCHIVO, ORIGINAL, ORIGINAL + "\n\ndef foo():\n    return 3\n")
    assert comprobacion.revisar(bien) is None
    anotado = _bloque(
        ARCHIVO, ORIGINAL, ORIGINAL + "\n\ndef foo() -> int:\n    return 3\n"
    )
    assert comprobacion.revisar(anotado) is None
    con_vallas = "```\n" + bien + "```"
    assert comprobacion.revisar(con_vallas) is None


def test_edicion_rechaza_lo_que_no_es_una_edicion_valida() -> None:
    comprobacion = EdicionAnadeFuncion(ARCHIVO, ORIGINAL, "foo", 3)
    funcion = "\n\ndef foo():\n    return 3\n"
    assert comprobacion.revisar("def foo():\n    return 3\n") is not None
    tocando_otro = _bloque("main.py", "print(1)\n", "print(1)\n" + funcion)
    assert "main.py" in (comprobacion.revisar(tocando_otro) or "")
    no_encaja = _bloque(ARCHIVO, "def resta(a, b):\n", "def resta(a, b):\n" + funcion)
    assert "no coincide" in (comprobacion.revisar(no_encaja) or "")
    reescribe = _bloque(
        ARCHIVO, ORIGINAL, "def suma(a, b):\n    return b + a\n" + funcion
    )
    assert "existían" in (comprobacion.revisar(reescribe) or "")
    numero = _bloque(ARCHIVO, ORIGINAL, ORIGINAL + "\n\ndef foo():\n    return 4\n")
    assert comprobacion.revisar(numero) is not None
    con_argumento = _bloque(
        ARCHIVO, ORIGINAL, ORIGINAL + "\n\ndef foo(x):\n    return 3\n"
    )
    assert comprobacion.revisar(con_argumento) is not None
    sin_sintaxis = _bloque(ARCHIVO, ORIGINAL, ORIGINAL + "\ndef foo(:\n    return 3\n")
    assert "Python válido" in (comprobacion.revisar(sin_sintaxis) or "")
    sin_cierre = f"{ARCHIVO}\n<<<<<<< SEARCH\n{ORIGINAL}=======\n{ORIGINAL}"
    assert "mal formados" in (comprobacion.revisar(sin_cierre) or "")
    solo_uno_de_dos = _bloque(ARCHIVO, ORIGINAL, ORIGINAL + funcion) + _bloque(
        "main.py", "x\n", "y\n"
    )
    assert comprobacion.revisar(solo_uno_de_dos) is not None
