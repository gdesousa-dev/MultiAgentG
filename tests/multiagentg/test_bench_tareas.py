"""Las 30 tareas de `mag bench` son verificables (P-031).

Una tarea verificable cumple tres cosas: su respuesta de referencia pasa sus
comprobaciones, una respuesta vacía o de relleno no pasa ninguna, y las
comprobaciones miran lo que dicen mirar (tipos, ficheros, líneas conservadas).
Con el bench anterior, que daba 1,0 a todo, nada de esto se podía afirmar.
"""

import json
import subprocess

import pytest

from multiagentg.application.bench import get_suite
from multiagentg.application.bench.checks import (
    Contiene,
    EdicionAnadeFuncion,
    ExactamenteIgual,
    FuncionSinSuma,
    LlamadaNativa,
    NoContiene,
    RespuestaFinal,
    SoloJson,
)
from multiagentg.application.bench.suite import TaskCategory
from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal
from tests.multiagentg.plazos import EjecutorHolgado

# El ejecutor de verdad con el plazo holgado: no se mide su plazo (P-102).
EJECUTOR = EjecutorHolgado()

RELLENO = ("", "   ", "No lo sé.", "OK", "```\n```", "{}", "ANSWER:")

#: Una respuesta nativa bien formada, tal y como la da la API (P-066).
_LLAMADA_NATIVA = {
    "id": "call-1",
    "type": "function",
    "function": {
        "name": "get_time",
        "arguments": json.dumps({"timezone": "Europe/Paris"}),
    },
}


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


def test_llamada_nativa_exige_tool_calls_nombre_argumentos_y_tipos() -> None:
    """P-066: la comprobación mira el campo nativo `tool_calls`, no el texto.

    Una llamada nativa es `[{"id", "type": "function", "function": {"name",
    "arguments"}}]`, con los argumentos en un JSON de texto. Lo que no tenga esa
    forma —el texto suelto, el JSON de antes, dos llamadas, ninguna— falla.
    """
    comprobacion = LlamadaNativa("get_time", {"timezone": "Europe/Paris"})

    def nativa(**cambios):
        llamada = json.loads(json.dumps(_LLAMADA_NATIVA))
        for ruta, valor in cambios.items():
            if ruta in ("nombre", "argumentos"):
                llave = "name" if ruta == "nombre" else "arguments"
                llamada["function"][llave] = valor
            else:
                llamada[ruta] = valor
        return [llamada]

    assert comprobacion.revisar(nativa()) is None
    assert comprobacion.revisar(json.dumps(nativa())) is None
    assert comprobacion.revisar(nativa(nombre="get_weather")) is not None
    assert (
        comprobacion.revisar(nativa(argumentos={"timezone": "Europe/Madrid"}))
        is not None
    )
    assert comprobacion.revisar(nativa(argumentos={"timezone": 5})) is not None
    assert comprobacion.revisar(nativa(argumentos='{"timezone": 5}')) is not None
    assert comprobacion.revisar(nativa(argumentos="no es JSON")) is not None
    assert comprobacion.revisar(nativa(argumentos=[1, 2])) is not None
    assert comprobacion.revisar(nativa(function=None)) is not None
    assert comprobacion.revisar([nativa()[0], nativa()[0]]) is not None
    assert comprobacion.revisar([]) is not None
    # El texto y el JSON-en-texto de antes ya no valen: eso medía P-066.
    assert comprobacion.revisar("get_time(Europe/Paris)") is not None
    assert comprobacion.revisar('{"tool": "get_time", "arguments": {}}') is not None
    assert comprobacion.revisar("") is not None


def test_las_tareas_nativas_mandan_tools_y_validan_la_estructura() -> None:
    """P-066: las `tool-N` son nativas y su verificación es estructural.

    Con el servidor falso que contesta `tool_calls`, las diez pasan; cuando
    contesta texto, las diez fallan. Cada petición llevó las herramientas de su
    tarea en el campo `tools`.
    """
    import asyncio

    from multiagentg.application.bench import BenchSuite, BenchTarget
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )
    from tests.multiagentg.servidor_falso import (
        Respuesta,
        ServidorFalso,
        ok,
        prompt_de,
        tools_de,
    )

    tareas = [t for t in get_suite() if t.category is TaskCategory.TOOL_CALLING]
    assert len(tareas) == 10
    por_prompt = {t.prompt: t for t in tareas}

    def perfil(url: str) -> BrainProfile:
        return BrainProfile("vivo", "local", url, "m", "A", "")

    def bien(prompt):
        return Respuesta(tool_calls=tuple(json.loads(por_prompt[prompt].reference)))

    with ServidorFalso(responder=bien) as servidor:
        objetivo = BenchTarget("vivo/m", perfil(servidor.url))
        bueno = asyncio.run(BenchSuite(LiteLLMTransport(), tareas).run_all(objetivo))
        chats = servidor.chats()
    assert bueno.total_score == 1.0 and bueno.passed == 10
    for chat in chats:
        tarea = por_prompt[prompt_de(chat)]
        # La petición lleva las herramientas de SU tarea, no unas fijas: la
        # única de la mayoría, las dos de `tool-7` y las tres de `tool-8`.
        assert tools_de(chat) == list(tarea.tools)
        assert tarea.tools[0]["type"] == "function"

    with ServidorFalso(responder=lambda prompt: ok("No lo sé.")) as servidor:
        objetivo = BenchTarget("vivo/m", perfil(servidor.url))
        malo = asyncio.run(BenchSuite(LiteLLMTransport(), tareas).run_all(objetivo))
    assert malo.total_score == 0.0 and malo.passed == 0 and malo.errors == 0
    assert all(r.reasons for r in malo.task_results)


def test_las_tareas_nativas_no_piden_json_en_el_texto() -> None:
    """El prompt de una tarea nativa es la petición, no una instrucción de texto.

    Las herramientas viajan en el campo `tools` de la API: pedir además un JSON
    en el texto es lo que medía P-066.
    """
    for tarea in (t for t in get_suite() if t.category is TaskCategory.TOOL_CALLING):
        assert tarea.tools, tarea.id
        assert "reply with ONLY a JSON object" not in tarea.prompt
        assert "Available tools:" not in tarea.prompt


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


def _edicion(cuerpo: str, nombre: str = "foo") -> str:
    """Un bloque válido que añade `nombre()` con el `cuerpo` dado (una línea)."""
    return _bloque(ARCHIVO, ORIGINAL, ORIGINAL + f"\n\ndef {nombre}():\n    {cuerpo}\n")


@pytest.mark.parametrize(
    "expresion",
    [
        *["1 + 2", "(1 + 2)", "6 // 2", "9 % 6", "-(-3)", "+3", "2 ** 2 - 1", "3 * 1"],
        *["0b11", "0x3", "1_0 - 7", "6 / 2", "3.0"],
    ],
)
def test_edicion_sin_ejecutor_acepta_la_aritmetica_de_literales(expresion) -> None:
    """P-082: `return 1 + 2` es una `foo()` que devuelve 3 y se daba por mala.

    Se resuelve sobre el árbol, sin ejecutar nada del modelo.
    """
    comprobacion = EdicionAnadeFuncion(ARCHIVO, ORIGINAL, "foo", 3)
    assert comprobacion.revisar(_edicion(f"return {expresion}")) is None


@pytest.mark.parametrize(
    "expresion",
    [
        *["4", "1 + 1", "2 * 3", "3 - 1", "-3", "7 // 2 + 1", "5 % 3", "3.5", "1 / 3"],
        *["True", "'3'", "None", "x", "int('3')", "len('abc')", "sum((1, 2))"],
        *["1 / 0", "1 // 0", "10 ** 400", "9 ** 9 ** 9", "1 << 4000", "3 + y"],
    ],
)
def test_edicion_sin_ejecutor_rechaza_lo_que_no_es_tres(expresion) -> None:
    """Un valor distinto, lo que solo se sabe ejecutando y lo que se sale de tope.

    `9 ** 9 ** 9` no se calcula: sin tope, esta comprobación no volvería.
    """
    comprobacion = EdicionAnadeFuncion(ARCHIVO, ORIGINAL, "foo", 3)
    assert comprobacion.revisar(_edicion(f"return {expresion}")) is not None


def test_edicion_sin_ejecutor_distingue_true_de_1() -> None:
    comprobacion = EdicionAnadeFuncion(ARCHIVO, ORIGINAL, "foo", 1)
    assert comprobacion.revisar(_edicion("return 1")) is None
    assert comprobacion.revisar(_edicion("return 2 - 1")) is None
    assert comprobacion.revisar(_edicion("return True")) is not None
    assert comprobacion.revisar(_edicion("return 1 == 1")) is not None


def test_sin_ejecutor_no_se_lanza_ningun_proceso(monkeypatch) -> None:
    """Ejecutar código del modelo exige `--ejecutar-codigo` (CLAUDE.md §6): sin
    ejecutor las ediciones se comprueban sobre el árbol y nada más."""

    def prohibido(*args, **kwargs):
        raise AssertionError("se lanzó un proceso sin ejecutor")

    monkeypatch.setattr(EjecutorPythonLocal, "ejecutar", prohibido)
    monkeypatch.setattr(subprocess, "Popen", prohibido)
    ediciones = [t for t in get_suite() if t.category is TaskCategory.MULTI_FILE_EDIT]
    assert len(ediciones) == 6
    for tarea in ediciones:
        numero = tarea.id.removeprefix("edit-")
        assert tarea.verify(tarea.reference) == []
        con_suma = tarea.reference.replace(f"return {numero}", f"return {numero} + 0")
        assert tarea.verify(con_suma) == []
        con_otro = tarea.reference.replace(f"return {numero}", "return 99")
        assert tarea.verify(con_otro) != []
    comprobaciones = [c for t in ediciones for c in t.checks]
    assert all(isinstance(c, EdicionAnadeFuncion) for c in comprobaciones)
    assert all(
        c.ejecutor is None for c in comprobaciones if isinstance(c, EdicionAnadeFuncion)
    )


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
