"""mag bench — mide un cerebro con tareas deterministas.

Cada tarea se manda de verdad al modelo por el transporte LLM del producto
(`LLMTransport`) y la respuesta se puntúa con las comprobaciones de la tarea
(`suite.py`): 1,0 si cumple todas, 0,0 si no. La puntuación del modelo es la
media sobre todas las tareas y de ella sale la banda.

Un error de red, un timeout o un fallo del proveedor en una tarea cuenta como
esa tarea fallada (con su motivo) y no detiene la medición. Si ninguna tarea
llegó a obtener respuesta, no se midió nada: el resultado es `unmeasured`, sin
puntuación, en vez de un C que no se ha ganado.

El informe lleva source='bench' solo cuando hubo medición. `mag bench` lo guarda
en un JSON y, cuando se le pasa el almacén de rankings, cada medición se registra
además en `model_rankings` con `source="bench"` (P-065): de ahí la lee el router,
que hasta hoy usaba solo la banda que declara brains.toml. Una medición que no
llegó no se registra: un fallo no borra la configuración manual.
"""

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TypeAlias

from multiagentg.application.bench.ejecutor import EjecutorPython
from multiagentg.application.bench.suite import (
    BenchTask,
    TaskCategory,
    get_suite,
    max_tokens_suite,
)
from multiagentg.application.brain_routing.transport import LLMTransport, ToolCall
from multiagentg.application.ladder.ranking import Band
from multiagentg.application.ladder.vigencia import (
    RankingsStore,
    fila_de_bench,
    measured_ref,
)
from multiagentg.domain.brain import BrainProfile, modelos_activos

__all__ = [
    "BAND_THRESHOLDS",
    "BenchResult",
    "BenchSuite",
    "BenchTarget",
    "BenchTask",
    "RankingsStore",
    "TaskCategory",
    "TaskResult",
    "UnknownTargetError",
    "band_for",
    "get_suite",
    "max_tokens_suite",
    "resolve_targets",
    "run_bench",
    "save_results",
]

JsonObject: TypeAlias = dict[str, object]

#: Umbrales de banda sobre la puntuación (0..1). Son provisionales: nadie los ha
#: calibrado contra modelos reales, así que la banda es una primera lectura de
#: esta suite y no una verdad (docs/guides/environment-and-tests.md, "The model
#: ladder is a hypothesis, not a measurement").
BAND_THRESHOLDS: tuple[tuple[str, float], ...] = (("S", 0.9), ("A", 0.75), ("B", 0.5))

#: Escala de los rankings (P-068, decisión del dueño): 0-100, la de las semillas
#: de `ladder`. El bench calcula de 0 a 1 (los umbrales de banda van en esa
#: escala) y multiplica por esto al guardar y al enseñar.
ESCALA_RANKING = 100.0


def a_escala(puntuacion: float | None) -> float | None:
    """Una puntuación 0-1 del bench en la escala 0-100 de los rankings."""
    return None if puntuacion is None else puntuacion * ESCALA_RANKING


#: Segundos por tarea si quien llama no dice otra cosa.
DEFAULT_TIMEOUT_S = 60.0

#: La guarda de la propia medición salta un 50 % después del timeout del
#: transporte, para que el aviso del transporte llegue antes que el de la guarda.
_HOLGURA_GUARDA = 1.5

_MAX_ERROR = 200


def band_for(score: float) -> str:
    for band, minimo in BAND_THRESHOLDS:
        if score >= minimo:
            return band
    return "C"


@dataclass
class TaskResult:
    task_id: str
    category: TaskCategory
    passed: bool
    score: float  # 0.0-1.0
    latency_ms: int
    error: str | None = None
    raw_output: str = ""
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class BenchTarget:
    """Qué se mide: un modelo de un perfil, con la clave ya resuelta.

    `blocked` explica por qué no se puede medir (por ejemplo, falta la clave); si
    trae texto no se hace ninguna petición.
    """

    model_ref: str
    profile: BrainProfile
    api_key: str | None = None
    blocked: str = ""


@dataclass
class BenchResult:
    model_ref: str
    total_score: float | None
    band: str
    task_results: list[TaskResult] = field(default_factory=list)
    measured_at: int = field(default_factory=lambda: int(time.time() * 1000))
    source: str = "bench"
    note: str = ""

    @property
    def measured(self) -> bool:
        return self.total_score is not None

    @property
    def passed(self) -> int:
        return sum(1 for r in self.task_results if r.passed)

    @property
    def errors(self) -> int:
        return sum(1 for r in self.task_results if r.error is not None)

    def by_category(self) -> dict[str, float]:
        """Puntuación media de cada categoría presente en los resultados."""
        agrupado: dict[str, list[float]] = {}
        for r in self.task_results:
            agrupado.setdefault(r.category.value, []).append(r.score)
        return {cat: sum(v) / len(v) for cat, v in agrupado.items()}

    def to_ranking(self) -> dict[str, object]:
        """La fila del ranking, en la escala 0-100 de las semillas (P-068)."""
        return {
            "model_ref": self.model_ref,
            "band": self.band,
            "score": a_escala(self.total_score),
            "measured_at": self.measured_at,
            "source": self.source,
            "passed": self.passed,
            "total": len(self.task_results),
            "errors": self.errors,
            "by_category": {
                c: s * ESCALA_RANKING for c, s in self.by_category().items()
            },
            "note": self.note,
        }

    def to_report(self) -> dict[str, object]:
        """El ranking más el detalle por tarea (sin el texto crudo del modelo)."""
        return {
            **self.to_ranking(),
            "tasks": [
                {
                    "id": r.task_id,
                    "category": r.category.value,
                    "passed": r.passed,
                    "latency_ms": r.latency_ms,
                    "error": r.error,
                    "reasons": r.reasons,
                }
                for r in self.task_results
            ],
        }


class UnknownTargetError(LookupError):
    """`--models` nombra un perfil o un modelo que no están en la configuración."""


def resolve_targets(
    profiles: Mapping[str, BrainProfile],
    default_profile: str,
    refs: Sequence[str],
    key_resolver: Callable[[BrainProfile], str | None],
) -> list[BenchTarget]:
    """Convierte `perfil` o `perfil/modelo` en objetivos a medir.

    Sin refs se mide el modelo principal del perfil por defecto. `perfil` es su
    modelo principal; `perfil/modelo` es uno de los modelos declarados del
    perfil. Lo que no existe es un error, no una suposición.
    """
    targets: list[BenchTarget] = []
    vistos: set[str] = set()
    for ref in refs or [default_profile]:
        nombre, _, modelo = ref.partition("/")
        perfil = profiles.get(nombre)
        if perfil is None:
            raise UnknownTargetError(
                f"perfil {nombre!r} desconocido; hay: {sorted(profiles)}"
            )
        if modelo:
            declarados = [m.id for m in perfil.models] or [perfil.model]
            if modelo not in declarados:
                raise UnknownTargetError(
                    f"modelo {modelo!r} no está en el perfil {nombre!r}; "
                    f"hay: {declarados}"
                )
            perfil = replace(perfil, model=modelo)
        elif not modelos_activos(perfil):
            raise UnknownTargetError(f"perfil {nombre!r} sin modelos activos")
        etiqueta = measured_ref(perfil)
        if etiqueta in vistos:
            continue
        vistos.add(etiqueta)
        clave = key_resolver(perfil)
        bloqueo = ""
        if perfil.api_key_env and not clave:
            bloqueo = (
                f"falta la clave: la variable {perfil.api_key_env} no está definida"
            )
        targets.append(BenchTarget(etiqueta, perfil, clave, bloqueo))
    return targets


def _error_corto(exc: BaseException) -> str:
    texto = " ".join(str(exc).split())
    return f"{type(exc).__name__}: {texto}"[:_MAX_ERROR]


class BenchSuite:
    """Pasa las tareas a un modelo por un transporte LLM y puntúa lo que contesta."""

    def __init__(
        self,
        transport: LLMTransport,
        tasks: list[BenchTask] | None = None,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        ejecutor: EjecutorPython | None = None,
    ):
        """`ejecutor` ejecuta el código del modelo en las tareas de la suite por
        defecto que lo piden; si se pasan `tasks`, cada una trae el suyo."""
        self.transport = transport
        self.tasks = tasks if tasks is not None else get_suite(ejecutor)
        self.timeout_s = timeout_s

    def _preguntar(
        self, task: BenchTask, target: BenchTarget
    ) -> tuple[str, list[ToolCall]]:
        """Manda la tarea al modelo y devuelve su texto y sus llamadas nativas.

        Las herramientas de la tarea viajan en el campo `tools` de la petición
        (P-066); una tarea sin herramientas no lo manda.
        """
        mensajes = [{"role": "user", "content": task.prompt}]
        # La respuesta del transporte trae los chunks y, además, lo que el
        # proveedor contó de la llamada (P-115). De los chunks salen el texto
        # y las llamadas (P-066): recorrerlos dos veces daba el texto bien y
        # las llamadas vacías, porque el generador ya estaba agotado.
        respuesta = self.transport.complete(
            target.profile,
            mensajes,
            target.api_key,
            tools=list(task.tools) or None,
        )
        trozos = respuesta.chunks
        return (
            "".join(t.text for t in trozos),
            [tc for t in trozos for tc in t.tool_calls],
        )

    async def run_task(self, task: BenchTask, target: BenchTarget) -> TaskResult:
        """Manda la tarea al modelo y puntúa su respuesta; nunca lanza por el modelo.

        El transporte es síncrono: va a un hilo y se le pone una guarda de
        tiempo, por si un transporte no respeta su propio timeout.
        """
        inicio = time.monotonic()
        try:
            texto, llamadas = await asyncio.wait_for(
                asyncio.to_thread(self._preguntar, task, target),
                timeout=self.timeout_s * _HOLGURA_GUARDA,
            )
        except TimeoutError:
            return self._fallo(task, inicio, f"sin respuesta en {self.timeout_s:g} s")
        except Exception as exc:
            return self._fallo(task, inicio, _error_corto(exc))
        # Una tarea con herramientas se puntúa sobre sus `tool_calls`, no sobre
        # el texto (P-066); las demás, sobre el texto de siempre.
        respuesta: object = llamadas if task.tools else texto
        # Comprobar puede ejecutar el código del modelo (un proceso y su plazo):
        # va a un hilo, como el transporte, para no parar el bucle de eventos.
        motivos = await asyncio.to_thread(task.verify, respuesta)
        return TaskResult(
            task_id=task.id,
            category=task.category,
            passed=not motivos,
            score=0.0 if motivos else 1.0,
            latency_ms=int((time.monotonic() - inicio) * 1000),
            raw_output=texto,
            reasons=motivos,
        )

    @staticmethod
    def _fallo(task: BenchTask, inicio: float, error: str) -> TaskResult:
        return TaskResult(
            task_id=task.id,
            category=task.category,
            passed=False,
            score=0.0,
            latency_ms=int((time.monotonic() - inicio) * 1000),
            error=error,
        )

    async def run_all(
        self,
        target: BenchTarget,
        on_task: Callable[[TaskResult], None] | None = None,
    ) -> BenchResult:
        if target.blocked:
            return self._sin_medir(target.model_ref, [], target.blocked)
        resultados: list[TaskResult] = []
        for task in self.tasks:
            resultado = await self.run_task(task, target)
            resultados.append(resultado)
            if on_task is not None:
                on_task(resultado)
        if all(r.error is not None for r in resultados):
            primero = next((r.error for r in resultados if r.error), "no hay tareas")
            return self._sin_medir(
                target.model_ref,
                resultados,
                f"ninguna tarea obtuvo respuesta; primer error: {primero}",
            )
        total = sum(r.score for r in resultados) / len(resultados)
        return BenchResult(
            model_ref=target.model_ref,
            total_score=total,
            band=band_for(total),
            task_results=resultados,
        )

    @staticmethod
    def _sin_medir(
        model_ref: str, resultados: list[TaskResult], motivo: str
    ) -> BenchResult:
        return BenchResult(
            model_ref=model_ref,
            total_score=None,
            band="unmeasured",
            task_results=resultados,
            source="unmeasured",
            note=motivo,
        )


def save_results(results: Sequence[BenchResult], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump([r.to_report() for r in results], f, indent=2, ensure_ascii=False)


def save_rankings(results: Sequence[BenchResult], rankings: RankingsStore) -> list[str]:
    """Files each measurement in `model_rankings`; returns what could not be filed.

    Only what was measured is filed: an `unmeasured` result says that nobody
    answered, and writing it would put a band that was never earned where the
    manual configuration of `brains.toml` is what should stay in force (P-065).
    The band travels decided by `band_for`; this is not a second decision.
    """
    sin_guardar: list[str] = []
    for resultado in results:
        if not resultado.measured:
            continue
        fila = fila_de_bench(
            resultado.model_ref,
            band=Band(resultado.band),
            score=a_escala(resultado.total_score),
            measured_at=resultado.measured_at,
            nota=resultado.note,
        )
        if not rankings.guardar(fila):
            sin_guardar.append(resultado.model_ref)
    return sin_guardar


async def run_bench(
    targets: Sequence[BenchTarget],
    transport: LLMTransport,
    output_path: Path | None = None,
    *,
    tasks: list[BenchTask] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    on_task: Callable[[BenchTarget, TaskResult], None] | None = None,
    ejecutor: EjecutorPython | None = None,
    rankings: RankingsStore | None = None,
) -> list[BenchResult]:
    """Measures each target, one after another, and optionally saves the report.

    With `rankings`, every measurement is also filed in `model_rankings` with
    `source="bench"`, which is where the router and `mag ladder` read the band
    from (P-065). Without it, the behaviour is the one from always: the JSON
    report and nothing else.
    """
    suite = BenchSuite(transport, tasks, timeout_s=timeout_s, ejecutor=ejecutor)
    results = []
    for target in targets:

        def avisar(resultado: TaskResult, objetivo: BenchTarget = target) -> None:
            if on_task is not None:
                on_task(objetivo, resultado)

        results.append(await suite.run_all(target, on_task=avisar))

    if output_path:
        save_results(results, output_path)
    if rankings is not None:
        save_rankings(results, rankings)

    return results
