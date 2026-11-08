"""Which ranking is in force for a profile: the measured one or the manual one.

The bench measures a model and files its row in `model_rankings` with
`source = "bench"` (P-065, the owner's decision of 2026-11-07). The router and
`mag ladder` read that row, but only when it still describes the brain that is
configured today and it has not gone stale. Anything else leaves the band that
`brains.toml` declares in force, and the reason for that fallback is said out
loud: a measurement never steps on a manual decision in silence, and the origin
of the band that routes is always visible.

One function decides for everybody, `en_vigor_por_perfil`: the router builds its
ladder with it and `mag ladder` prints it, so what is shown is what routes. The
band itself is never recomputed here — it is decided once, by the bench, when the
measurement is written (`band_for`).
"""

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from multiagentg.application.ladder.ranking import Band, ModelRanking
from multiagentg.domain.brain import BrainProfile, modelos_activos

#: How long a measurement is worth trusting, in epoch ms (30 days). Past it the
#: model may have changed under our feet — another quant, another provider,
#: another endpoint — so the router goes back to the band `brains.toml` declares
#: instead of routing by an old measurement. A named constant and not a number in
#: the condition, because the limit is a decision, not arithmetic.
_DIA_MS = 24 * 60 * 60 * 1000
VIGENCIA_MEDICION_MS = 30 * _DIA_MS

#: Version of the benchmark that produced a measurement: its 30 tasks and their
#: checks. It travels with the row so `mag ladder` can say which bench measured
#: the band that is in force; a row written by an older bench is not presented as
#: if the current one had written it.
BENCH_VERSION = "1"

#: Key under which the bench version travels inside the row's `notes` column
#: (the table has no column of its own and gaining one would need a migration).
_NOTES_VERSION_KEY = "bench_version"

#: Origin of the band that is in force.
SOURCE_BENCH = "bench"
SOURCE_MANUAL = "manual"


class RankingsStore(Protocol):
    """Port of the measured rankings: the bench writes, the router reads.

    `cargar` returns what has been measured and `guardar` files one row. Neither
    of them takes the caller down when the database fails: a ranking is an aid
    for routing, not a requirement of it.
    """

    def cargar(self) -> list[ModelRanking]: ...

    def guardar(self, ranking: ModelRanking) -> bool: ...


@dataclass(frozen=True, slots=True)
class RankingEnVigor:
    """What is in force for one profile, and why when it is the manual band.

    `perfil` is the ladder's key (the profile name, which is what failover hops
    between); `ref` is `perfil/modelo`, the label a measurement is filed under.
    `motivo` is empty when the measured band is the one in force.
    """

    perfil: str
    ref: str
    band: Band
    source: str
    score: float | None = None
    measured_at: int | None = None
    bench_version: str | None = None
    motivo: str = ""

    def a_ranking(self) -> ModelRanking:
        """The ladder row: what the router orders bands by."""
        return ModelRanking(
            model_ref=self.perfil,
            band=self.band,
            score=self.score,
            measured_at=self.measured_at,
            source=self.source,
        )


def measured_ref(perfil: BrainProfile) -> str:
    """The reference a measurement of this profile is filed under.

    The bench labels a target `perfil/modelo` (`resolve_targets`), so the same
    label is what the router looks for: a measurement of another model of the
    profile, or of the profile under another name, is not about this brain and
    does not apply to it.
    """
    return f"{perfil.name}/{perfil.model}"


def notas_de_bench(nota: str = "") -> str:
    """The `notes` the bench leaves in its row: its version and, if any, why."""
    carga: dict[str, str] = {_NOTES_VERSION_KEY: BENCH_VERSION}
    if nota:
        carga["note"] = nota
    return json.dumps(carga, sort_keys=True, separators=(",", ":"))


def version_de_bench(notes: str) -> str | None:
    """The bench version a row's `notes` carries, or None if it says nothing.

    A row written by hand, or by an older bench that left plain text, carries no
    version, and that is said instead of guessed.
    """
    try:
        carga = json.loads(notes)
    except TypeError, ValueError:
        return None
    if not isinstance(carga, dict):
        return None
    version = carga.get(_NOTES_VERSION_KEY)
    return version if isinstance(version, str) else None


def fila_de_bench(
    model_ref: str,
    *,
    band: Band,
    score: float | None,
    measured_at: int,
    nota: str = "",
) -> ModelRanking:
    """The ranking row the bench writes: `source="bench"` with its version.

    The band and the score arrive decided (`band_for` and the 0-100 scale of
    `a_escala`): this is the one place that gives the row its shape, so the
    writer and the reader cannot disagree about what a bench row means.
    """
    return ModelRanking(
        model_ref=model_ref,
        band=band,
        score=score,
        measured_at=measured_at,
        source=SOURCE_BENCH,
        notes=notas_de_bench(nota),
    )


def en_vigor_por_perfil(
    perfiles: Mapping[str, BrainProfile],
    mediciones: Sequence[ModelRanking],
    ahora_ms: int | None = None,
) -> list[RankingEnVigor]:
    """What is in force for every profile with active models, in file order.

    A measurement counts only when it is about the profile's configured model
    (`measured_ref`) and it has not gone stale (`VIGENCIA_MEDICION_MS`); any
    other case leaves `brains.toml` in force with the reason in `motivo`.
    """
    ahora = ahora_ms if ahora_ms is not None else int(time.time() * 1000)
    por_ref = {m.model_ref: m for m in mediciones if m.source == SOURCE_BENCH}
    return [
        _en_vigor(nombre, perfil, por_ref.get(measured_ref(perfil)), ahora)
        for nombre, perfil in perfiles.items()
        if modelos_activos(perfil)
    ]


def rankings_de_perfiles(
    perfiles: Mapping[str, BrainProfile],
    mediciones: Sequence[ModelRanking],
    ahora_ms: int | None = None,
) -> list[ModelRanking]:
    """The ladder of these profiles: one row per profile, with the band in force."""
    return [
        en_vigor.a_ranking()
        for en_vigor in en_vigor_por_perfil(perfiles, mediciones, ahora_ms)
    ]


def _manual(nombre: str, perfil: BrainProfile, motivo: str) -> RankingEnVigor:
    """The band `brains.toml` declares, with the reason it stayed in force."""
    return RankingEnVigor(
        perfil=nombre,
        ref=measured_ref(perfil),
        band=Band(perfil.band),
        source=SOURCE_MANUAL,
        motivo=motivo,
    )


def _en_vigor(
    nombre: str,
    perfil: BrainProfile,
    medicion: ModelRanking | None,
    ahora_ms: int,
) -> RankingEnVigor:
    """The profile's measured band if it applies, its manual band if it does not."""
    if medicion is None:
        return _manual(nombre, perfil, "no bench measurement for this model")
    if medicion.measured_at is None:
        return _manual(nombre, perfil, "the measurement carries no date")
    antiguedad = ahora_ms - medicion.measured_at
    if antiguedad > VIGENCIA_MEDICION_MS:
        dias = antiguedad // _DIA_MS
        limite = VIGENCIA_MEDICION_MS // _DIA_MS
        return _manual(
            nombre, perfil, f"the measurement is {dias} days old (limit {limite})"
        )
    return RankingEnVigor(
        perfil=nombre,
        ref=measured_ref(perfil),
        band=medicion.band,
        source=SOURCE_BENCH,
        score=medicion.score,
        measured_at=medicion.measured_at,
        bench_version=version_de_bench(medicion.notes),
    )
