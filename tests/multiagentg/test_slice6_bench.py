"""Slice 6 — mag bench: medir, no opinar.

El ejecutor pasa las tareas a un transporte LLM y puntúa lo que contesta. Aquí se
prueba con un transporte de prueba (el puerto es de la aplicación) y, para el
camino por HTTP real, con el servidor falso y el transporte LiteLLM del producto.
"""

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from multiagentg.application.bench import (
    BenchSuite,
    BenchTarget,
    UnknownTargetError,
    band_for,
    get_suite,
    max_tokens_suite,
    resolve_targets,
    run_bench,
)
from multiagentg.application.bench.bench import TaskCategory
from multiagentg.application.brain_routing.transport import (
    Completion,
    TextChunk,
    TransportFailure,
)
from multiagentg.domain.brain import BrainModel, BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.transporte_acotado import (
    transporte_acotado,
)
from tests.multiagentg.plazos import PLAZO_HOLGADO_S, RETENCION_S, EjecutorHolgado
from tests.multiagentg.servidor_falso import (
    Respuesta,
    ServidorFalso,
    ok,
    puerto_libre,
    segun_tarea,
)

PERFIL = BrainProfile("p", "openai_compatible", "http://x.example/v1", "m-1", "B", "")
OBJETIVO = BenchTarget("p/m-1", PERFIL)
# La tarea `instr-1` ejecuta el código del modelo (P-070): con el ejecutor de
# verdad y un plazo holgado, porque aquí no se mide el plazo (P-102).
EJECUTOR = EjecutorHolgado()


class Transporte:
    """Un transporte LLM de prueba: contesta cada prompt con `responder(prompt)`."""

    def __init__(self, responder) -> None:
        self.responder = responder
        self.llamadas: list[tuple[str, str | None, str]] = []

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        prompt = messages[-1]["content"]
        self.llamadas.append((profile.model, api_key, prompt))
        texto = self.responder(prompt)
        if tools:
            # La `reference` de una tarea con herramientas es ya la forma exacta
            # de `tool_calls` (P-066). Una respuesta que no es ese JSON se
            # devuelve como texto: es un fallo de la tarea, no un error.
            try:
                nativas = json.loads(texto)
            except ValueError:
                return Completion((TextChunk(texto),))
            if isinstance(nativas, list):
                return Completion((TextChunk(texto, tool_calls=tuple(nativas)),))
        return Completion((TextChunk(texto),))


def _referencias():
    por_prompt = {t.prompt: t for t in get_suite()}
    return lambda prompt: por_prompt[prompt].reference


def test_suite_has_30_tasks() -> None:
    suite = get_suite()
    assert len(suite) == 30
    cats = [t.category for t in suite]
    assert cats.count(TaskCategory.TOOL_CALLING) == 10
    assert cats.count(TaskCategory.MULTI_FILE_EDIT) == 6
    assert cats.count(TaskCategory.LONG_CONTEXT) == 5
    assert cats.count(TaskCategory.INSTRUCTION_FOLLOWING) == 5
    assert cats.count(TaskCategory.REASONING) == 4


def test_tasks_are_deterministic() -> None:
    assert [t.id for t in get_suite()] == [t.id for t in get_suite()]


@pytest.mark.parametrize(
    ("puntuacion", "banda"),
    [(1.0, "S"), (0.9, "S"), (0.89, "A"), (0.75, "A"), (0.74, "B"), (0.5, "B"),
     (0.49, "C"), (0.0, "C")],
)  # fmt: skip
def test_la_banda_sale_de_la_puntuacion(puntuacion, banda) -> None:
    assert band_for(puntuacion) == banda


def test_un_modelo_que_responde_bien_todo_puntua_uno_y_banda_s() -> None:
    transporte = Transporte(_referencias())
    resultado = asyncio.run(BenchSuite(transporte, ejecutor=EJECUTOR).run_all(OBJETIVO))
    assert resultado.total_score == 1.0 and resultado.band == "S"
    assert resultado.source == "bench" and resultado.measured
    assert len(resultado.task_results) == 30 and resultado.errors == 0
    assert resultado.to_ranking()["source"] == "bench"
    assert {m for m, _k, _p in transporte.llamadas} == {"m-1"}


def test_un_modelo_que_responde_mal_no_puntua_nada() -> None:
    resultado = asyncio.run(
        BenchSuite(Transporte(lambda p: "No lo sé.")).run_all(OBJETIVO)
    )
    assert resultado.total_score == 0.0 and resultado.band == "C"
    assert resultado.passed == 0 and resultado.errors == 0
    assert all(r.reasons for r in resultado.task_results)


def test_la_puntuacion_es_la_fraccion_de_tareas_acertadas() -> None:
    referencias = _referencias()
    tareas = get_suite()
    acertadas = {t.prompt for t in tareas[:23]}
    transporte = Transporte(lambda p: referencias(p) if p in acertadas else "nada")
    resultado = asyncio.run(BenchSuite(transporte, ejecutor=EJECUTOR).run_all(OBJETIVO))
    assert resultado.total_score == pytest.approx(23 / 30)
    assert resultado.band == "A"
    assert resultado.by_category()["tool_calling"] == 1.0
    assert resultado.by_category()["reasoning"] == 0.0


def test_las_tareas_reciben_la_clave_del_objetivo() -> None:
    transporte = Transporte(lambda p: "x")
    objetivo = BenchTarget("p/m-1", PERFIL, api_key="sk-prueba")
    asyncio.run(BenchSuite(transporte, get_suite()[:2]).run_all(objetivo))
    assert {k for _m, k, _p in transporte.llamadas} == {"sk-prueba"}


def test_un_fallo_del_transporte_cuenta_como_tarea_fallida_y_no_para_nada() -> None:
    referencias = _referencias()

    def responder(prompt: str) -> str:
        if prompt.startswith("Below are two files"):
            raise TransportFailure(FailureKind.UPSTREAM, "caído")
        if "SECRET" in prompt:
            raise RuntimeError("explotó " + "x" * 500)
        return referencias(prompt)

    resultado = asyncio.run(
        BenchSuite(Transporte(responder), ejecutor=EJECUTOR).run_all(OBJETIVO)
    )
    assert len(resultado.task_results) == 30
    assert resultado.errors == 11 and resultado.passed == 19
    assert resultado.total_score == pytest.approx(19 / 30)
    assert resultado.measured and resultado.band == "B"
    error_edicion = next(
        r.error for r in resultado.task_results if r.task_id == "edit-1"
    )
    error_largo = next(r.error for r in resultado.task_results if r.task_id == "long-1")
    assert error_edicion is not None and "TransportFailure" in error_edicion
    assert error_largo is not None and "RuntimeError" in error_largo
    assert len(error_largo) <= 200


def test_si_ninguna_tarea_obtiene_respuesta_no_se_midio_nada() -> None:
    def cae(prompt: str) -> str:
        raise TransportFailure(FailureKind.AUTHENTICATION, "clave inválida")

    resultado = asyncio.run(BenchSuite(Transporte(cae)).run_all(OBJETIVO))
    assert resultado.total_score is None and not resultado.measured
    assert resultado.band == "unmeasured" and resultado.source == "unmeasured"
    assert resultado.errors == 30 and "clave inválida" in resultado.note
    ranking = resultado.to_ranking()
    assert ranking["score"] is None and ranking["band"] == "unmeasured"


def test_un_objetivo_bloqueado_no_hace_ninguna_peticion() -> None:
    transporte = Transporte(lambda p: "x")
    bloqueado = BenchTarget("p/m-1", PERFIL, blocked="falta la clave: VAR")
    resultado = asyncio.run(BenchSuite(transporte).run_all(bloqueado))
    assert transporte.llamadas == []
    assert resultado.band == "unmeasured" and resultado.note == "falta la clave: VAR"


def test_un_transporte_que_ignora_su_timeout_no_cuelga_la_medicion() -> None:
    liberar = threading.Event()

    def lento(prompt: str) -> str:
        liberar.wait(RETENCION_S)
        return "x"

    suite = BenchSuite(Transporte(lento), get_suite()[:2], timeout_s=0.1)

    async def medir():
        inicio = time.monotonic()
        try:
            return await suite.run_all(OBJETIVO), time.monotonic() - inicio
        finally:
            # Sin esto `asyncio.run` esperaría a los hilos dormidos al cerrar.
            liberar.set()

    resultado, espera = asyncio.run(medir())
    # Volvió con el transporte aún dormido: la guarda cortó, no el transporte.
    assert espera < RETENCION_S
    assert resultado.errors == 2
    assert all("sin respuesta" in (r.error or "") for r in resultado.task_results)


def test_on_task_avisa_de_cada_tarea_en_cuanto_termina() -> None:
    vistas = []
    asyncio.run(
        BenchSuite(Transporte(lambda p: "x"), get_suite()[:3]).run_all(
            OBJETIVO, on_task=vistas.append
        )
    )
    assert [r.task_id for r in vistas] == ["tool-1", "tool-2", "tool-3"]


def test_run_bench_guarda_el_informe_con_lo_medido(tmp_path: Path) -> None:
    salida = tmp_path / "sub" / "results.json"
    objetivos = [BenchTarget("a/m", PERFIL), BenchTarget("b/m", PERFIL)]
    resultados = asyncio.run(
        run_bench(
            objetivos,
            Transporte(_referencias()),
            output_path=salida,
            ejecutor=EJECUTOR,
        )
    )
    assert [r.model_ref for r in resultados] == ["a/m", "b/m"]
    datos = json.loads(salida.read_text(encoding="utf-8"))
    assert [d["model_ref"] for d in datos] == ["a/m", "b/m"]
    assert datos[0]["source"] == "bench" and datos[0]["score"] == 100.0
    assert datos[0]["band"] == "S" and len(datos[0]["tasks"]) == 30
    assert "raw_output" not in datos[0]["tasks"][0]


def _perfiles():
    return {
        "uno": BrainProfile(
            "uno",
            "openai_compatible",
            "http://x/v1",
            "m-1",
            "A",
            "CLAVE_UNO",
            models=(
                BrainModel("m-1", True, "active", "manual"),
                BrainModel("m-2", True, "active", "manual"),
            ),
        ),
        "dos": BrainProfile("dos", "local", "http://y/v1", "solo", "C", ""),
    }


def test_resolve_targets_por_defecto_mide_el_modelo_principal_del_defecto() -> None:
    objetivos = resolve_targets(_perfiles(), "dos", [], lambda p: None)
    assert [(o.model_ref, o.profile.model) for o in objetivos] == [("dos/solo", "solo")]


def test_resolve_targets_acepta_perfil_y_perfil_barra_modelo_sin_repetir() -> None:
    objetivos = resolve_targets(
        _perfiles(), "dos", ["uno", "uno/m-2", "uno/m-1", "dos"], lambda p: "k"
    )
    assert [o.model_ref for o in objetivos] == ["uno/m-1", "uno/m-2", "dos/solo"]
    assert [o.profile.model for o in objetivos] == ["m-1", "m-2", "solo"]
    assert objetivos[0].api_key == "k" and not objetivos[0].blocked


def test_resolve_targets_bloquea_lo_que_pide_clave_y_no_la_tiene() -> None:
    objetivos = resolve_targets(_perfiles(), "dos", ["uno", "dos"], lambda p: None)
    assert "CLAVE_UNO" in objetivos[0].blocked
    assert objetivos[1].blocked == ""


def test_resolve_targets_rechaza_lo_que_no_existe() -> None:
    with pytest.raises(UnknownTargetError, match=r"mock-model.*dos.*uno"):
        resolve_targets(_perfiles(), "dos", ["mock-model"], lambda p: None)
    with pytest.raises(UnknownTargetError, match="m-9"):
        resolve_targets(_perfiles(), "dos", ["uno/m-9"], lambda p: None)
    with pytest.raises(UnknownTargetError, match="otro"):
        resolve_targets(_perfiles(), "dos", ["dos/otro"], lambda p: None)


def test_max_tokens_de_la_suite_es_el_de_la_tarea_mas_larga() -> None:
    assert max_tokens_suite() == max(t.max_tokens for t in get_suite()) >= 1000


def test_por_http_real_los_fallos_y_timeouts_puntuan_cero_sin_tumbar_el_bench() -> None:
    """Servidor con cinco comportamientos: bien, mal, 500, colgado y caído.

    The hung task is scored by the transport's own 2 s deadline, which is what
    this measures. The bench guard behind it is only a safety net (P-102, rule 2
    of `plazos.py`), so it runs with `PLAZO_HOLGADO_S`: in CI run 42412080997 the
    guard's 3 s (`timeout_s * _HOLGURA_GUARDA`, `application/bench/bench.py`) cut
    `tool-1` — which answers correctly — because the loaded runner spent that
    long in litellm's startup before the request was even sent, and the task was
    scored `sin respuesta en 2 s` with 3010 ms measured. litellm's own 2 s never
    fired there; locally that deadline cuts a retained read at 2.05 s.
    """
    tareas = get_suite()[:5]
    por_prompt = {t.prompt: t for t in tareas}
    orden = [t.prompt for t in tareas]

    def responder(prompt: str) -> Respuesta:
        posicion = orden.index(por_prompt[prompt].prompt)
        if posicion == 2:
            return Respuesta(estado=500)
        if posicion == 3:
            # El retardo se aplica a la respuesta que la tarea espera, nativa o
            # de texto (P-066), nunca a un cuerpo vacío.
            tarea = por_prompt[prompt]
            if getattr(tarea, "tools", ()):
                return Respuesta(
                    tool_calls=tuple(json.loads(tarea.reference)), retraso_s=RETENCION_S
                )
            return Respuesta(texto=tarea.reference, retraso_s=RETENCION_S)
        if posicion == 1:
            # El "mal" de una tarea nativa es otra llamada nativa, con el nombre
            # equivocado (P-066); el texto de antes ni siquiera era una respuesta.
            tarea = por_prompt[prompt]
            if getattr(tarea, "tools", ()):
                falsa: list[dict[str, object]] = [
                    {
                        "index": 0,
                        "id": "otra",
                        "type": "function",
                        "function": {
                            "name": "herramienta_que_no_es",
                            "arguments": "{}",
                        },
                    }
                ]
                return Respuesta(tool_calls=tuple(falsa))
            return ok("respuesta equivocada")
        return segun_tarea(por_prompt[prompt])

    with ServidorFalso(responder=responder) as srv:
        perfil = BrainProfile("p", "openai_compatible", srv.url, "modelo-a", "B", "")
        # The 2 s is the transport's deadline and this is what the test measures:
        # `tool-4` must be scored by a timeout. The bench guard is the safety net
        # (P-102, rule 2 of `plazos.py`), so it runs holgado and decides no pass.
        transporte = transporte_acotado(timeout_s=2.0, max_tokens=max_tokens_suite())
        inicio = time.monotonic()
        resultado = asyncio.run(
            BenchSuite(transporte, tareas, timeout_s=PLAZO_HOLGADO_S).run_all(
                BenchTarget("p/modelo-a", perfil)
            )
        )
        duracion = time.monotonic() - inicio
    por_id = {r.task_id: r for r in resultado.task_results}
    assert por_id["tool-1"].passed and por_id["tool-1"].error is None
    assert not por_id["tool-2"].passed and por_id["tool-2"].error is None
    assert por_id["tool-3"].error is not None and "500" in por_id["tool-3"].error
    assert por_id["tool-4"].error is not None
    # The hung task is scored by the transport's deadline, never by the guard:
    # "sin respuesta en N s" is the guard's message (`application/bench/bench.py`).
    assert "sin respuesta" not in (por_id["tool-4"].error or "")
    assert por_id["tool-5"].passed
    assert resultado.passed == 2 and resultado.errors == 2
    assert resultado.total_score == pytest.approx(2 / 5) and resultado.band == "C"
    # The hung task was cut by the transport's 2 s while the server held its
    # answer: the guard is still there behind it, but it is not what scores.
    assert duracion < RETENCION_S
    assert len(srv.chats()) == 5
    cuerpo = srv.chats()[0].cuerpo
    assert cuerpo["max_tokens"] == max_tokens_suite() and cuerpo["temperature"] == 0


def test_por_http_real_un_servidor_caido_da_error_en_cada_tarea() -> None:
    perfil = BrainProfile(
        "p", "openai_compatible", f"http://127.0.0.1:{puerto_libre()}/v1", "m", "B", ""
    )
    transporte = transporte_acotado(timeout_s=2, max_tokens=100)
    resultado = asyncio.run(
        BenchSuite(transporte, get_suite()[:3], timeout_s=2).run_all(
            BenchTarget("p/m", perfil)
        )
    )
    assert resultado.errors == 3 and resultado.band == "unmeasured"


def test_el_ranking_del_bench_va_en_la_escala_de_las_semillas() -> None:
    """P-068: el bench guardaba 0-1 y las semillas van de 0 a 100; mezclados, un
    modelo medido perfecto (1.0) quedaba detrás de cualquier semilla (95.0).
    Decisión del dueño: 0-100 en todo; el bench multiplica por 100 al guardar."""
    from multiagentg.application.bench.bench import BenchResult, TaskResult
    from multiagentg.application.ladder import (
        SEED_RANKINGS,
        Band,
        ModelRanking,
        sort_by_intelligence,
    )

    tareas = [
        TaskResult("t1", TaskCategory.REASONING, True, 1.0, 1),
        TaskResult("t2", TaskCategory.TOOL_CALLING, True, 1.0, 1),
    ]
    fila = BenchResult("medido/perfecto", 1.0, "S", tareas).to_ranking()
    assert fila["score"] == 100.0
    assert fila["by_category"] == {"reasoning": 100.0, "tool_calling": 100.0}
    puntuacion = fila["score"]
    assert isinstance(puntuacion, float)
    medido = ModelRanking(
        "medido/perfecto", Band(str(fila["band"])), puntuacion, source="bench"
    )
    ordenados = sort_by_intelligence([*SEED_RANKINGS, medido])
    assert ordenados[0].model_ref == "medido/perfecto"


def test_lo_medido_se_registra_y_lo_no_medido_no(tmp_path) -> None:
    """P-065: `save_rankings` deja en `model_rankings` lo que se midió de verdad, con
    la banda decidida por `band_for` y la versión del bench. Un resultado
    `unmeasured` no se registra: nadie contestó, y escribir una banda que no se ha
    ganado borraría la configuración manual que debe seguir en vigor."""
    from multiagentg.application.bench.bench import (
        BenchResult,
        TaskResult,
        save_rankings,
    )
    from multiagentg.application.ladder.ranking import Band
    from multiagentg.application.ladder.vigencia import BENCH_VERSION
    from multiagentg.infrastructure.store.rankings_sqlite import RankingsSqlite

    medido = BenchResult(
        "p/m",
        1.0,
        "S",
        [TaskResult("t1", TaskCategory.REASONING, True, 1.0, 1)],
        measured_at=1_800_000_000_000,
    )
    sin_medir = BenchResult(
        "p/otro", None, "unmeasured", [], source="unmeasured", note="nadie contestó"
    )
    rankings = RankingsSqlite(tmp_path / "mag.db")
    assert save_rankings([medido, sin_medir], rankings) == []
    [fila] = rankings.todas()
    assert fila.model_ref == "p/m" and fila.band is Band.S
    assert fila.score == 100.0 and fila.measured_at == 1_800_000_000_000
    assert fila.source == "bench"
    assert json.loads(fila.notes)["bench_version"] == BENCH_VERSION
