"""`ladder.vigencia`: which band is in force for a profile, and why.

The bench measures a model and files its row in `model_rankings` with
`source="bench"` (P-065, the owner's decision of 2026-11-07). Here is checked the
single rule that decides what the router and `mag ladder` read: a measurement
counts when it is about the profile's configured model and it has not gone stale;
anything else leaves the band `brains.toml` declares in force, with the reason
said out loud, so a measurement never steps on a manual decision in silence.

The adapter is checked too: it files rows in `mag.db` next to the code store's
connection, and a database that cannot be read answers "nothing measured" instead
of taking the router down with it.
"""

import json
from pathlib import Path

import pytest

from multiagentg.application.ladder.ranking import Band, ModelRanking
from multiagentg.application.ladder.vigencia import (
    BENCH_VERSION,
    VIGENCIA_MEDICION_MS,
    en_vigor_por_perfil,
    fila_de_bench,
    measured_ref,
    rankings_de_perfiles,
    version_de_bench,
)
from multiagentg.domain.brain import BrainModel, BrainProfile
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore
from multiagentg.infrastructure.store.rankings_sqlite import (
    RankingsNoDisponibles,
    RankingsSqlite,
)

_DIA_MS = 24 * 60 * 60 * 1000


def _perfil(
    nombre: str = "falso", modelo: str = "modelo-a", banda: str = "B"
) -> BrainProfile:
    return BrainProfile(
        nombre, "openai_compatible", "http://127.0.0.1:1/v1", modelo, banda, ""
    )


def _tienda(**perfiles: BrainProfile) -> BrainProfileStore:
    return BrainProfileStore(
        profiles=dict(perfiles), default_profile=next(iter(perfiles), "falso")
    )


def test_una_medicion_de_este_modelo_y_vigente_es_la_que_manda() -> None:
    """The measurement of the configured model, inside `VIGENCIA_MEDICION_MS`, is
    the band in force and it carries its date, its score and the bench version."""
    tienda = _tienda(falso=_perfil(banda="B"))
    ahora = 1_800_000_000_000
    fila = fila_de_bench(
        "falso/modelo-a", band=Band.S, score=99.0, measured_at=ahora - _DIA_MS
    )
    en_vigor = en_vigor_por_perfil(tienda.profiles, [fila], ahora_ms=ahora)[0]
    assert en_vigor.band == Band.S and en_vigor.source == "bench"
    assert en_vigor.score == 99.0 and en_vigor.measured_at == ahora - _DIA_MS
    assert en_vigor.bench_version == BENCH_VERSION
    assert en_vigor.motivo == ""
    assert en_vigor.a_ranking() == ModelRanking(
        "falso", Band.S, 99.0, measured_at=ahora - _DIA_MS, source="bench"
    )


def test_en_el_limite_exacto_la_medicion_sigue_vigente() -> None:
    tienda = _tienda(falso=_perfil())
    fila = fila_de_bench(
        "falso/modelo-a", band=Band.S, score=99.0, measured_at=1_800_000_000_000
    )
    justo = en_vigor_por_perfil(
        tienda.profiles, [fila], ahora_ms=1_800_000_000_000 + VIGENCIA_MEDICION_MS
    )[0]
    assert justo.band == Band.S, "en el límite la medición todavía vale"


def test_una_medicion_caducada_no_pisa_la_manual() -> None:
    """Past the currency limit the band goes back to `brains.toml` and the age is
    said, so nobody has to guess why the measured band is not the one in force."""
    tienda = _tienda(falso=_perfil(banda="B"))
    ahora = 1_800_000_000_000
    fila = fila_de_bench("falso/modelo-a", band=Band.S, score=99.0, measured_at=ahora)
    caducada = en_vigor_por_perfil(
        tienda.profiles, [fila], ahora_ms=ahora + VIGENCIA_MEDICION_MS + _DIA_MS
    )[0]
    assert caducada.band == Band.B and caducada.source == "manual"
    assert caducada.motivo == "the measurement is 31 days old (limit 30)"
    assert caducada.bench_version is None and caducada.score is None


def test_la_vigencia_es_una_constante_nombrada() -> None:
    """El límite que decide la caducidad es uno solo, y el motivo lo cita."""
    dias = VIGENCIA_MEDICION_MS // _DIA_MS
    assert dias == 30
    tienda = _tienda(falso=_perfil())
    fila = fila_de_bench("falso/modelo-a", band=Band.S, score=99.0, measured_at=0)
    en_vigor = en_vigor_por_perfil(
        tienda.profiles, [fila], ahora_ms=(dias + 1) * _DIA_MS
    )[0]
    assert en_vigor.source == "manual"
    assert f"(limit {dias})" in en_vigor.motivo


def test_una_medicion_de_otro_modelo_no_aplica() -> None:
    """Compatible means the same model: the row of `falso/otro` does not change the
    band of `falso/modelo-a`, which is the model the profile has configured."""
    tienda = _tienda(falso=_perfil())
    fila = fila_de_bench("falso/otro", band=Band.S, score=100.0, measured_at=1)
    en_vigor = en_vigor_por_perfil(tienda.profiles, [fila], ahora_ms=1)[0]
    assert en_vigor.band == Band.B and en_vigor.source == "manual"
    assert en_vigor.motivo == "no bench measurement for this model"
    assert measured_ref(_perfil()) == "falso/modelo-a"


def test_sin_medicion_manda_la_banda_manual() -> None:
    tienda = _tienda(falso=_perfil(banda="A"))
    en_vigor = en_vigor_por_perfil(tienda.profiles, [])[0]
    assert en_vigor.band == Band.A and en_vigor.source == "manual"
    assert en_vigor.motivo == "no bench measurement for this model"


def test_una_medicion_sin_fecha_no_decide() -> None:
    tienda = _tienda(falso=_perfil())
    sin_fecha = ModelRanking("falso/modelo-a", Band.S, 90.0, None, None, None, "bench")
    en_vigor = en_vigor_por_perfil(tienda.profiles, [sin_fecha])[0]
    assert en_vigor.band == Band.B and en_vigor.source == "manual"
    assert "no date" in en_vigor.motivo


def test_un_perfil_sin_modelos_activos_no_entra_en_la_escalera() -> None:
    apagado = BrainProfile(
        "apagado",
        "openai_compatible",
        "http://127.0.0.1:1/v1",
        "m-off",
        "A",
        "",
        (BrainModel("m-off", False, "active", "manual"),),
    )
    tienda = _tienda(apagado=apagado, falso=_perfil())
    assert [v.perfil for v in en_vigor_por_perfil(tienda.profiles, [])] == ["falso"]


def test_la_escalera_se_ordenta_por_la_banda_en_vigor() -> None:
    """`rankings_de_perfiles` is what the router loads: one row per profile, keyed
    by the profile name, with the band in force."""
    tienda = _tienda(
        falso=_perfil("falso", "modelo-a", "B"), otro=_perfil("otro", "modelo-b", "B")
    )
    mediciones = [
        fila_de_bench("falso/modelo-a", band=Band.S, score=100.0, measured_at=1),
        fila_de_bench("otro/modelo-b", band=Band.B, score=60.0, measured_at=1),
    ]
    assert [
        (r.model_ref, r.band, r.source)
        for r in rankings_de_perfiles(tienda.profiles, mediciones, ahora_ms=1)
    ] == [("falso", Band.S, "bench"), ("otro", Band.B, "bench")]


# ------------------------------------------------------- la fila que escribe el bench
def test_la_fila_de_bench_lleva_su_version_y_se_lee() -> None:
    fila = fila_de_bench(
        "p/m", band=Band.A, score=80.0, measured_at=5, nota="motor lento"
    )
    assert fila.source == "bench" and fila.band == Band.A
    assert fila.score == 80.0 and fila.measured_at == 5
    assert json.loads(fila.notes)["note"] == "motor lento"
    assert version_de_bench(fila.notes) == BENCH_VERSION
    assert version_de_bench("nota de mano") is None
    assert version_de_bench("") is None


def test_una_fila_cuya_banda_no_es_de_la_tabla_se_ignora() -> None:
    """A database edited by hand is not believed: a band that is not one of the
    five the table allows is dropped, and the profile falls back to its manual
    band instead of guessing one."""
    assert (
        RankingsSqlite._a_ranking(("p/m", "D", 1.0, None, None, 1, "bench", "")) is None
    )
    leida = RankingsSqlite._a_ranking(("p/m", "A", None, None, None, 1, "bench", ""))
    assert leida is not None and leida.score is None and leida.band == Band.A


def test_el_adaptador_guarda_y_relee_en_mag_db(tmp_path: Path) -> None:
    rankings = RankingsSqlite(tmp_path / "mag.db")
    assert rankings.guardar(
        fila_de_bench("p/m", band=Band.A, score=80.0, measured_at=5)
    )
    assert rankings.guardar(
        fila_de_bench("p/m", band=Band.S, score=95.0, measured_at=6)
    )
    [guardada] = rankings.todas()
    assert guardada.band == Band.S and guardada.measured_at == 6
    assert guardada.score == 95.0 and guardada.source == "bench"
    assert version_de_bench(guardada.notes) == BENCH_VERSION
    assert rankings.error is None


def test_una_base_sin_la_tabla_no_tiene_nada_medido(tmp_path: Path) -> None:
    """An installation whose `mag.db` predates the table: nothing is measured and
    reading it does not create anything."""
    db = tmp_path / "mag.db"
    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE metadata(key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)"
    )
    conn.commit()
    conn.close()
    rankings = RankingsSqlite(db)
    assert rankings.todas() == [] and rankings.error is None
    assert rankings.guardar(fila_de_bench("p/m", band=Band.A, score=1.0, measured_at=1))
    assert [f.model_ref for f in rankings.todas()] == ["p/m"]


def test_una_base_ilegible_no_tumba_al_que_lee(tmp_path: Path) -> None:
    """The record of measurements is an aid, not a requirement: when it cannot be
    read, nothing is measured (`cargar`) and the reason stays in `error`."""
    db = tmp_path / "mag.db"
    db.write_bytes(b"esto no es una base de datos sqlite")
    adaptador = RankingsSqlite(db)
    assert adaptador.cargar() == []
    assert adaptador.error is not None
    with pytest.raises(RankingsNoDisponibles):
        adaptador.todas()


def test_leer_sin_base_no_crea_el_fichero(tmp_path: Path) -> None:
    rankings = RankingsSqlite(tmp_path / "mag.db")
    assert rankings.cargar() == []
    assert not (tmp_path / "mag.db").exists()
