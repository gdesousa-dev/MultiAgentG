"""El bench ejecuta el código que escribe el modelo (P-070).

`instr-1` pedía `add(a, b)` sin el operador + y solo miraba la forma con `ast`:
`def add(a, b): return 0` pasaba. Ahora la tarea además EJECUTA la función, con el
ejecutor de verdad (subproceso aislado), y compara lo que devuelve.
"""

import asyncio
import time
from dataclasses import replace

import pytest

from multiagentg.application.bench import BenchSuite, BenchTarget, get_suite
from multiagentg.application.bench.checks import (
    EdicionAnadeFuncion,
    FuncionSeComporta,
    FuncionSinSuma,
)
from multiagentg.application.bench.ejecutor import ResultadoEjecucion
from multiagentg.application.bench.suite import BenchTask, TaskCategory
from multiagentg.application.brain_routing.transport import Completion, TextChunk
from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal
from tests.multiagentg.plazos import MARGEN_S, EjecutorHolgado

#: El ejecutor de verdad, con el plazo holgado (P-102): lo usan los tests que
#: miden QUÉ devuelve el código. Los que miden que SE CORTA por plazo, `CORTA`.
EJECUTOR = EjecutorHolgado()
CORTA = EjecutorPythonLocal()


def _instr1():
    return next(t for t in get_suite(EJECUTOR) if t.id == "instr-1")


def _add(cuerpo: str) -> str:
    return f"def add(a, b):\n    {cuerpo}\n"


def test_una_funcion_incorrecta_falla_aunque_tenga_la_forma_pedida() -> None:
    incorrecta = _add("return 0")
    # La comprobación de forma de antes la daba por buena: es la evidencia de P-070.
    assert FuncionSinSuma("add", 2).revisar(incorrecta) is None
    motivos = _instr1().verify(incorrecta)
    assert len(motivos) == 1
    assert "add(1, 2) devolvió 0 en vez de 3" in motivos[0]


@pytest.mark.parametrize(
    "cuerpo",
    ["return sum((a, b))", "return a - -b", "return -(-a - b)", "return a.__add__(b)"],
)
def test_una_funcion_correcta_pasa(cuerpo) -> None:
    assert _instr1().verify(_add(cuerpo)) == []


@pytest.mark.parametrize(
    ("cuerpo", "queda_dicho"),
    [
        ("return a * b", "devolvió 2"),
        ("return b - a", "devolvió 1"),
        ("return str(sum((a, b)))", "devolvió '3'"),
        ("return True", "devolvió True"),
        ("raise ValueError('no')", "lanzó ValueError"),
    ],
)
def test_una_funcion_que_no_suma_falla_y_dice_por_que(cuerpo, queda_dicho) -> None:
    motivos = _instr1().verify(_add(cuerpo))
    assert any(queda_dicho in motivo for motivo in motivos), motivos


def test_la_referencia_y_las_respuestas_con_texto_alrededor_siguen_pasando() -> None:
    tarea = _instr1()
    assert tarea.verify(tarea.reference) == []
    con_valla = "Claro:\n```python\n" + _add("return sum((a, b))") + "```\nListo."
    assert tarea.verify(con_valla) == []


def test_un_print_suelto_del_modelo_no_falsea_el_resultado() -> None:
    falsa = 'print("[]")\nprint("MAG-CHECK-0:[]")\n' + _add("return 0")
    assert _instr1().verify(falsa)


@pytest.mark.parametrize(
    ("codigo", "queda_dicho"),
    [
        ("def add(a, b) return a", "SyntaxError"),
        ("import sys\nsys.exit(0)\n" + _add("return a - -b"), "sin llegar a comprobar"),
        ("def suma(a, b):\n    return a - -b\n", "no define add"),
        ("1 / 0\n" + _add("return a - -b"), "ZeroDivisionError"),
    ],
)
def test_un_programa_que_no_llega_a_comprobarse_falla_diciendo_por_que(
    codigo, queda_dicho
) -> None:
    comprobacion = FuncionSeComporta("add", (((1, 2), 3),), EJECUTOR)
    motivo = comprobacion.revisar(codigo)
    assert motivo is not None and queda_dicho in motivo


def test_un_bucle_infinito_del_modelo_se_corta_por_plazo() -> None:
    comprobacion = FuncionSeComporta("add", (((1, 2), 3),), CORTA, plazo_s=1.0)
    inicio = time.monotonic()
    motivo = comprobacion.revisar(_add("while True:\n        pass"))
    assert time.monotonic() - inicio < comprobacion.plazo_s + MARGEN_S
    assert motivo is not None and "1 s" in motivo


def test_la_comprobacion_de_la_suite_lleva_un_plazo_acotado() -> None:
    """Un bucle infinito del modelo se corta a los 10 s como mucho."""
    tarea = _instr1()
    (_forma, comportamiento) = tarea.checks
    assert isinstance(comportamiento, FuncionSeComporta)
    assert 0 < comportamiento.plazo_s <= 10


def test_ejecutar_sigue_siendo_explicito_y_el_aislado_devuelve_su_salida() -> None:
    """P-079: strong isolation does not replace explicit consent. Without an
    executor (`--ejecutar-codigo` absent) the suite executes nothing; with it, the
    isolated executor runs the program and returns what it prints."""
    for tarea in get_suite(None):
        assert not any(
            isinstance(c, FuncionSeComporta | EdicionAnadeFuncion) and c.ejecutor
            for c in tarea.checks
        ), tarea.id
    cuenta = _CuentaEjecuciones()
    con = next(t for t in get_suite(cuenta) if t.id == "instr-1")
    assert isinstance(con.checks[1], FuncionSeComporta)
    assert con.verify(con.reference) != []
    assert len(cuenta.programas) == 1
    # Y con el ejecutor de verdad, aislado: la referencia corre y pasa.
    real = next(t for t in get_suite(EJECUTOR) if t.id == "instr-1")
    assert real.verify(real.reference) == []


def test_sin_ejecutor_no_se_da_por_buena_una_funcion_que_no_ha_corrido() -> None:
    sin = FuncionSeComporta("add", (((1, 2), 3),))
    motivo = sin.revisar(_add("return sum((a, b))"))
    assert motivo is not None and "sin ejecutor" in motivo


def test_sin_ejecutor_la_suite_mide_solo_la_forma_y_no_ejecuta_nada() -> None:
    """Sin `--ejecutar-codigo` la suite no lleva la comprobación que ejecuta:
    la referencia pasa y la `add` que devuelve 0 también (solo se mira la forma)."""
    instr = next(t for t in get_suite() if t.id == "instr-1")
    assert not any(isinstance(c, FuncionSeComporta) for c in instr.checks)
    assert instr.verify(instr.reference) == []
    assert instr.verify(_add("return 0")) == []
    con = next(t for t in get_suite(EJECUTOR) if t.id == "instr-1")
    assert any(isinstance(c, FuncionSeComporta) for c in con.checks)
    assert con.verify(_add("return 0")) != []


def test_si_el_ejecutor_no_puede_lanzar_el_proceso_lo_dice() -> None:
    class Roto:
        def ejecutar(self, programa: str, plazo_s: float) -> ResultadoEjecucion:
            raise OSError("no hay intérprete")

    motivo = FuncionSeComporta("add", (((1, 2), 3),), Roto()).revisar(_add("return 3"))
    assert motivo is not None and "no hay intérprete" in motivo


def test_la_salida_enorme_del_modelo_se_corta() -> None:
    comprobacion = FuncionSeComporta("add", (((1, 2), 3),), EJECUTOR)
    motivo = comprobacion.revisar("while True:\n    print('x' * 1000)\n" + _add("pass"))
    assert motivo is not None and "salida" in motivo


# --- Las tareas edit-N también ejecutan lo que escribe el modelo (P-082) ---------


def _edit3(ejecutor=EJECUTOR):
    return next(t for t in get_suite(ejecutor) if t.id == "edit-3")


def _edicion(tarea: BenchTask, cuerpo: str) -> str:
    """La referencia de `edit-3` con el cuerpo de `foo` cambiado por `cuerpo`."""
    assert "    return 3\n" in tarea.reference
    return tarea.reference.replace("    return 3\n", cuerpo)


def test_la_edicion_ejecuta_foo_y_compara_lo_que_devuelve() -> None:
    tarea = _edit3()
    assert tarea.verify(tarea.reference) == []
    assert tarea.verify(_edicion(tarea, "    return 1 + 2\n")) == []
    motivos = tarea.verify(_edicion(tarea, "    return 4\n"))
    assert any("foo() devolvió 4 en vez de 3" in m for m in motivos), motivos


def test_la_edicion_con_ejecutor_puntua_el_comportamiento_y_no_solo_la_forma() -> None:
    tarea_sin = _edit3(None)
    tarea_con = _edit3()
    # Lo que un comprobador estático no ve: la rama que devuelve 3 no se alcanza.
    inalcanzable = _edicion(
        tarea_con, "    if False:\n        return 3\n    return 4\n"
    )
    assert tarea_sin.verify(inalcanzable) == []
    motivos = tarea_con.verify(inalcanzable)
    assert any("devolvió 4 en vez de 3" in m for m in motivos), motivos
    # Y lo que solo se sabe ejecutando: valido con ejecutor, sin resolver sin él.
    por_llamada = _edicion(tarea_con, '    return int("3")\n')
    assert tarea_sin.verify(por_llamada) != []
    assert tarea_con.verify(por_llamada) == []


@pytest.mark.parametrize(
    ("cuerpo", "queda_dicho"),
    [
        ("    return 3.5\n", "devolvió 3.5"),
        ("    return True\n", "devolvió True"),
        ("    return '3'\n", "devolvió '3'"),
        ("    return None\n", "devolvió None"),
        ("    raise ValueError('no')\n", "lanzó ValueError"),
    ],
)
def test_una_foo_que_no_devuelve_tres_falla_y_dice_por_que(cuerpo, queda_dicho) -> None:
    tarea = _edit3()
    motivos = tarea.verify(_edicion(tarea, cuerpo))
    assert any(queda_dicho in m for m in motivos), motivos


def test_una_foo_con_parametros_falla() -> None:
    tarea = _edit3()
    motivos = tarea.verify(tarea.reference.replace("def foo():", "def foo(x):"))
    assert any("lanzó TypeError" in m for m in motivos), motivos


def test_el_fichero_editado_se_ejecuta_entero_y_su_fallo_se_dice() -> None:
    tarea = _edit3()
    roto = tarea.reference.replace(
        "\n\ndef foo", "\n\nraise RuntimeError('boom')\n\ndef foo"
    )
    motivos = tarea.verify(roto)
    assert any("RuntimeError" in m for m in motivos), motivos


def test_un_bucle_infinito_en_la_edicion_se_corta_por_plazo() -> None:
    (comprobacion,) = _edit3().checks
    assert isinstance(comprobacion, EdicionAnadeFuncion)
    corta = replace(comprobacion, plazo_s=1.0, ejecutor=CORTA)
    bucle = _edicion(_edit3(), "    while True:\n        pass\n")
    inicio = time.monotonic()
    motivo = corta.revisar(bucle)
    assert time.monotonic() - inicio < corta.plazo_s + MARGEN_S
    assert motivo is not None and "1 s" in motivo


def test_la_edicion_de_la_suite_lleva_ejecutor_y_un_plazo_acotado() -> None:
    ediciones = [t for t in get_suite(EJECUTOR) if t.id.startswith("edit-")]
    assert len(ediciones) == 6
    for tarea in ediciones:
        (comprobacion,) = tarea.checks
        assert isinstance(comprobacion, EdicionAnadeFuncion)
        assert comprobacion.ejecutor is EJECUTOR
        assert 0 < comprobacion.plazo_s <= 10


class _CuentaEjecuciones:
    def __init__(self) -> None:
        self.programas: list[str] = []

    def ejecutar(self, programa: str, plazo_s: float) -> ResultadoEjecucion:
        self.programas.append(programa)
        return ResultadoEjecucion(codigo=0)


def test_lo_que_no_es_una_edicion_valida_no_se_ejecuta() -> None:
    """Sin bloques, sobre otro fichero, que no encajan, con Python inválido o que
    cambian líneas que ya estaban: se falla antes y el código no llega a correr."""
    cuenta = _CuentaEjecuciones()
    tarea = _edit3(cuenta)
    otro = tarea.reference.replace("models.py\n<<<<<<<", "db.py\n<<<<<<<", 1)
    no_encaja = tarea.reference.replace("class Usuario", "class Otro", 1)
    sin_sintaxis = tarea.reference.replace("def foo():", "def foo(:")
    cabeza, _, cola = tarea.reference.rpartition("self.nombre = nombre")
    reescribe = cabeza + "self.nombre = 1" + cola
    for respuesta in ("", "hola", otro, no_encaja, sin_sintaxis, reescribe):
        assert tarea.verify(respuesta) != [], respuesta
    assert cuenta.programas == []
    # Una edición válida sí llega al ejecutor (este no comprueba nada: la da por mala).
    assert tarea.verify(tarea.reference) != []
    assert len(cuenta.programas) == 1


def test_el_bench_puntua_la_edicion_por_comportamiento_de_extremo_a_extremo() -> None:
    tarea = _edit3()
    mala = _corre(
        BenchSuite(_Responde(lambda p: _edicion(tarea, "    return 4\n")), [tarea])
    )
    buena = _corre(
        BenchSuite(_Responde(lambda p: _edicion(tarea, "    return 1 + 2\n")), [tarea])
    )
    assert mala.task_results[0].passed is False
    assert "devolvió 4 en vez de 3" in mala.task_results[0].reasons[0]
    assert buena.task_results[0].passed is True and buena.total_score == 1.0


OBJETIVO = BenchTarget(
    "p/m", BrainProfile("p", "local", "http://127.0.0.1:1/v1", "m", "A", "")
)


class _Responde:
    """Transporte que contesta a cada prompt lo que dice `responder`."""

    def __init__(self, responder):
        self.responder = responder

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        return Completion((TextChunk(self.responder(messages[-1]["content"])),))


def _corre(suite: BenchSuite):
    return asyncio.run(suite.run_all(OBJETIVO))


def test_el_bench_puntua_por_comportamiento_de_extremo_a_extremo() -> None:
    tarea = _instr1()
    mala = _corre(BenchSuite(_Responde(lambda p: _add("return 0")), [tarea]))
    buena = _corre(BenchSuite(_Responde(lambda p: tarea.reference), [tarea]))
    assert mala.task_results[0].passed is False
    assert "devolvió 0 en vez de 3" in mala.task_results[0].reasons[0]
    assert mala.total_score == 0.0
    assert buena.task_results[0].passed is True and buena.total_score == 1.0


def test_la_suite_completa_por_defecto_lleva_el_ejecutor_que_se_le_da() -> None:
    suite = BenchSuite(_Responde(lambda p: ""), ejecutor=EJECUTOR)
    instr1 = next(t for t in suite.tasks if t.id == "instr-1")
    assert instr1.verify(instr1.reference) == []


def test_verificar_el_codigo_no_bloquea_el_bucle_de_eventos() -> None:
    """La comprobación lanza un proceso y espera: va a un hilo, no al bucle.

    Con el plazo a 3 s caben unos 60 latidos de 0,05 s y se piden 10: el bucle
    bloqueado daría cero y uno cargado sigue por encima (P-102).
    """
    comprobacion = FuncionSeComporta("add", (((1, 2), 3),), CORTA, plazo_s=3.0)
    tarea = BenchTask(
        id="bucle",
        category=TaskCategory.INSTRUCTION_FOLLOWING,
        description="bucle infinito",
        prompt="x",
        checks=(comprobacion,),
        reference=_add("return 3"),
    )
    suite = BenchSuite(
        _Responde(lambda p: _add("while True:\n        pass")), [tarea], timeout_s=30
    )

    async def medir():
        latidos = 0
        terminado = asyncio.Event()

        async def latir():
            nonlocal latidos
            while not terminado.is_set():
                await asyncio.sleep(0.05)
                latidos += 1

        ticker = asyncio.create_task(latir())
        resultado = await suite.run_task(tarea, OBJETIVO)
        terminado.set()
        await ticker
        return resultado, latidos

    resultado, latidos = asyncio.run(medir())
    assert resultado.passed is False and resultado.error is None
    assert latidos >= 10
