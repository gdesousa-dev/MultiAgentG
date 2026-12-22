"""Salud persistida: sobrevive al reinicio y filtra al arrancar."""

import pytest

from multiagentg.application.ladder.health import HealthState, ProviderHealth
from multiagentg.infrastructure.store.salud_sqlite import SaludNoDisponible, SaludSqlite
from tests.multiagentg.bd_rota import bloquear_escrituras, escribir_basura


def test_guardar_y_recargar(tmp_path):
    db = tmp_path / "mag.db"
    tienda = SaludSqlite(db)
    assert tienda.cargar() == {}
    tienda.guardar(
        ProviderHealth("g", "m", HealthState.COOLING, reset_at=9_999_999_999_999)
    )
    recargado = SaludSqlite(db).cargar()
    assert recargado["g"].state == HealthState.COOLING
    assert recargado["g"].reset_at == 9_999_999_999_999


def test_ok_no_persiste_ruido(tmp_path):
    db = tmp_path / "mag.db"
    tienda = SaludSqlite(db)
    tienda.guardar(ProviderHealth("g", "m", HealthState.OK))
    assert SaludSqlite(db).cargar() == {}


def test_router_persiste_fallo_y_nuevo_router_lo_ve(tmp_path):
    from multiagentg.application.brain_routing.router import BrainRouter
    from multiagentg.application.brain_routing.transport import TransportFailure
    from multiagentg.domain.brain import BrainProfile
    from multiagentg.domain.failures import FailureKind
    from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

    perfiles = {
        "g": BrainProfile(
            "g", "openai_compatible", "https://x.example/v1", "m", "B", ""
        )
    }
    tienda_store = BrainProfileStore(profiles=perfiles, default_profile="g")

    class Falla:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            raise TransportFailure(FailureKind.RATE_LIMIT, "x", 60_000)

    salud = SaludSqlite(tmp_path / "mag.db")

    r1 = BrainRouter(tienda_store, Falla(), salud=salud)
    with pytest.raises(TransportFailure):
        r1.chat([{"role": "user", "content": "hi"}], model="g")
    r2 = BrainRouter(tienda_store, Falla(), salud=salud)
    assert "g" in r2.ladder.health
    assert r2.ladder.health["g"].state == HealthState.COOLING


def test_guardar_dice_si_persistio(tmp_path):
    """P-069: `guardar` devuelve si quedó escrito, no traga el fallo en silencio."""
    db = tmp_path / "mag.db"
    caducado = ProviderHealth("g", "m", HealthState.COOLING, reset_at=1)
    tienda = SaludSqlite(db)
    assert tienda.guardar(caducado) is True
    assert tienda.error is None
    bloquear_escrituras(db)
    assert tienda.guardar(ProviderHealth("g", "m", HealthState.OK)) is False
    assert tienda.error is not None and "readonly" in tienda.error
    assert SaludSqlite(db).todas() == [caducado]


def test_guardar_con_una_bd_que_no_es_sqlite_devuelve_false(tmp_path):
    db = tmp_path / "mag.db"
    escribir_basura(db)
    tienda = SaludSqlite(db)
    assert tienda.guardar(ProviderHealth("g", "m", HealthState.COOLING)) is False
    assert tienda.error is not None


def test_purgar_cuenta_solo_lo_persistido(tmp_path):
    db = tmp_path / "mag.db"
    tienda = SaludSqlite(db)
    tienda.guardar(ProviderHealth("a", "m", HealthState.COOLING, reset_at=100))
    tienda.guardar(ProviderHealth("b", "m", HealthState.EXHAUSTED, reset_at=100))
    bloquear_escrituras(db)
    purga = tienda.purgar_expirados(ahora_ms=5_000)
    assert (purga.persistidas, purga.sin_persistir) == (0, 2)
    assert {h.state for h in tienda.todas()} == {
        HealthState.COOLING,
        HealthState.EXHAUSTED,
    }


def test_todas_distingue_sin_registro_de_no_se_pudo_leer(tmp_path):
    """Sin registro es una lista vacía; ilegible es un error con su motivo."""
    assert SaludSqlite(tmp_path / "nuevo.db").todas() == []
    ilegible = tmp_path / "mag.db"
    escribir_basura(ilegible)
    with pytest.raises(SaludNoDisponible, match="not a database"):
        SaludSqlite(ilegible).todas()
    with pytest.raises(SaludNoDisponible, match="unable to open"):
        SaludSqlite(tmp_path).todas()


def test_cargar_no_tumba_al_router_con_una_bd_ilegible(tmp_path):
    """El router sigue ignorando el registro: sin fallos previos, pero sin caer."""
    from multiagentg.application.brain_routing.router import BrainRouter
    from multiagentg.domain.brain import BrainProfile
    from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

    db = tmp_path / "mag.db"
    escribir_basura(db)
    salud = SaludSqlite(db)
    assert salud.cargar() == {}
    perfiles = {
        "g": BrainProfile(
            "g", "openai_compatible", "https://x.example/v1", "m", "B", ""
        )
    }
    router = BrainRouter(
        BrainProfileStore(profiles=perfiles, default_profile="g"),
        transport=None,
        salud=salud,
    )
    assert router.ladder.health == {}


def test_fallos_activos_lee_estricto_y_cargar_tolerante(tmp_path):
    db = tmp_path / "mag.db"
    tienda = SaludSqlite(db)
    tienda.guardar(ProviderHealth("g", "m", HealthState.COOLING, reset_at=10_000))
    assert set(tienda.fallos_activos(ahora_ms=5_000)) == {"g"}
    assert tienda.fallos_activos(ahora_ms=20_000) == {}
    escribir_basura(db)
    assert tienda.cargar() == {}
    with pytest.raises(SaludNoDisponible):
        tienda.fallos_activos()
