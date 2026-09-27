"""Salud persistida: sobrevive al reinicio y filtra al arrancar."""

from multiagentg.application.ladder.health import HealthState, ProviderHealth
from multiagentg.infrastructure.store.salud_sqlite import SaludSqlite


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
        def complete(self, profile, messages, api_key):
            raise TransportFailure(FailureKind.RATE_LIMIT, "x", 60_000)

    salud = SaludSqlite(tmp_path / "mag.db")

    import pytest

    r1 = BrainRouter(tienda_store, Falla(), salud=salud)
    with pytest.raises(TransportFailure):
        r1.chat([{"role": "user", "content": "hi"}], model="g")
    r2 = BrainRouter(tienda_store, Falla(), salud=salud)
    assert "g" in r2.ladder.health
    assert r2.ladder.health["g"].state == HealthState.COOLING
