"""El bench ejecuta el código que escribe el modelo (P-070).

`instr-1` pedía `add(a, b)` sin el operador + y solo miraba la forma con `ast`:
`def add(a, b): return 0` pasaba. Ahora la tarea además EJECUTA la función, con el
ejecutor de verdad (subproceso aislado), y compara lo que devuelve.
"""

import asyncio
import time

import pytest

from multiagentg.application.bench import BenchSuite, BenchTarget, get_suite
from multiagentg.application.bench.checks import FuncionSeComporta, FuncionSinSuma
from multiagentg.application.bench.ejecutor import ResultadoEjecucion
from multiagentg.application.bench.suite import BenchTask, TaskCategory
from multiagentg.application.brain_routing.transport import TextChunk
from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal

EJECUTOR = EjecutorPythonLocal()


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
    comprobacion = FuncionSeComporta("add", (((1, 2), 3),), EJECUTOR, plazo_s=1.0)
    inicio = time.monotonic()
    motivo = comprobacion.revisar(_add("while True:\n        pass"))
    assert time.monotonic() - inicio < 10
    assert motivo is not None and "1 s" in motivo


def test_la_comprobacion_de_la_suite_lleva_un_plazo_acotado() -> None:
    """Un bucle infinito del modelo se corta a los 10 s como mucho."""
    tarea = _instr1()
    (_forma, comportamiento) = tarea.checks
    assert isinstance(comportamiento, FuncionSeComporta)
    assert 0 < comportamiento.plazo_s <= 10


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


OBJETIVO = BenchTarget(
    "p/m", BrainProfile("p", "local", "http://127.0.0.1:1/v1", "m", "A", "")
)


class _Responde:
    """Transporte que contesta a cada prompt lo que dice `responder`."""

    def __init__(self, responder):
        self.responder = responder

    def complete(self, profile, messages, api_key):
        return [TextChunk(self.responder(messages[-1]["content"]))]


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
    """La comprobación lanza un proceso y espera: va a un hilo, no al bucle."""
    comprobacion = FuncionSeComporta("add", (((1, 2), 3),), EJECUTOR, plazo_s=1.0)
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
