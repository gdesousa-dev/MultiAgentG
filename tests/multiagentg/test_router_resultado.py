"""El resultado del router publica la bajada de banda (PC-03, plan §6.3).

La decisión de failover ya la calcula: `FailoverDecision.is_band_drop`, con
`from_band` y `to_band`. Lo que faltaba es que llegara a quien recibe
`RouterResult`, que es la superficie que comparten la CLI y el servidor: el
plan pide avisar en la sesión, no en un log.
"""

from multiagentg.application.brain_routing.router import BrainRouter, RouterResult
from multiagentg.application.brain_routing.transport import (
    Completion,
    TextChunk,
    TransportFailure,
)
from multiagentg.application.ladder.ranking import Band
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore


class TransporteGuiado:
    """Falla los perfiles del script y contesta el resto con su texto."""

    def __init__(self, fallan, texto="contestado"):
        self.fallan = set(fallan)
        self.texto = texto
        self.calls = []

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        self.calls.append(profile.name)
        if profile.name in self.fallan:
            raise TransportFailure(FailureKind.UPSTREAM, f"cae {profile.name}")
        return Completion((TextChunk(self.texto),))


def _tienda(*perfiles):
    """Perfiles como (nombre, banda); el primero es el perfil por defecto."""
    profiles = {
        nombre: BrainProfile(
            nombre,
            "openai_compatible",
            f"https://{nombre}.example/v1",
            f"m-{nombre}",
            banda,
            "",
        )
        for nombre, banda in perfiles
    }
    return BrainProfileStore(profiles=profiles, default_profile=perfiles[0][0])


def test_sin_salto_no_hay_bajada_de_banda():
    router = BrainRouter(_tienda(("solo", "A")), TransporteGuiado([]))
    resultado = router.chat([{"role": "user", "content": "hi"}])
    assert resultado.band_drop is False
    assert resultado.from_band is None
    assert resultado.to_band is None


def test_salto_dentro_de_la_misma_banda_no_es_bajada():
    router = BrainRouter(
        _tienda(("caido", "A"), ("vivo", "A")), TransporteGuiado(["caido"])
    )
    resultado = router.chat([{"role": "user", "content": "hi"}], model="caido")
    assert resultado.profile_name == "vivo"
    assert resultado.hopped is True
    assert resultado.band_drop is False
    assert resultado.from_band == Band.A
    assert resultado.to_band == Band.A


def test_salto_a_otra_banda_se_publica_como_bajada():
    router = BrainRouter(
        _tienda(("caido", "S"), ("vivo", "C")), TransporteGuiado(["caido"])
    )
    resultado = router.chat([{"role": "user", "content": "hi"}], model="caido")
    assert resultado.profile_name == "vivo"
    assert resultado.hopped is True
    assert resultado.band_drop is True
    assert resultado.from_band == Band.S
    assert resultado.to_band == Band.C


def test_el_resultado_sigue_construyendose_sin_bandas():
    """Los cuatro campos de antes siguen valiendo: nada existente se rompe."""
    resultado = RouterResult("texto", "m", "perfil", False)
    assert resultado.text == "texto"
    assert resultado.responded_model == "m"
    assert resultado.profile_name == "perfil"
    assert resultado.hopped is False
    assert resultado.band_drop is False
