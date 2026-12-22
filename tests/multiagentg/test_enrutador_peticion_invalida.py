"""Una petición inválida no salta de cerebro (P-080).

Un 400 o un 422 dicen que la petición es la culpable, no el cerebro: otro cerebro
recibiría lo mismo (más coste, el mismo texto enviado a otro proveedor) y, si
respondiera, taparía el error de quien llama. El router corta en el primero y deja
el fallo a la vista, con el perfil que lo dio.
"""

import pytest

from multiagentg.application.brain_routing.router import BrainRouter
from multiagentg.application.brain_routing.transport import (
    Completion,
    TextChunk,
    TransportFailure,
)
from multiagentg.application.ladder.failover import Ladder
from multiagentg.application.ladder.ranking import Band, ModelRanking
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

MENSAJES = [{"role": "user", "content": "hi"}]


@pytest.fixture
def almacen():
    perfiles = {
        nombre: BrainProfile(
            nombre, "local", "http://127.0.0.1:11434/v1", "qwen3:8b", "A", ""
        )
        for nombre in ("a", "b")
    }
    return BrainProfileStore(profiles=perfiles, default_profile="a")


class Guion:
    def __init__(self, fallo: FailureKind):
        self.fallo = fallo
        self.llamadas: list[str] = []

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        self.llamadas.append(profile.name)
        if profile.name == "a":
            raise TransportFailure(self.fallo, "400 del proveedor")
        return Completion((TextChunk("respondió b"),))


def test_invalid_request_no_salta_al_siguiente_cerebro(almacen):
    transporte = Guion(FailureKind.INVALID_REQUEST)
    router = BrainRouter(almacen, transporte)
    with pytest.raises(TransportFailure) as caught:
        router.chat(MENSAJES, model="a")
    assert caught.value.kind is FailureKind.INVALID_REQUEST
    assert transporte.llamadas == ["a"]
    assert router.last_profile is not None
    assert router.last_profile.name == "a"


def test_un_fallo_del_cerebro_sigue_saltando(almacen):
    transporte = Guion(FailureKind.UPSTREAM)
    resultado = BrainRouter(almacen, transporte).chat(MENSAJES, model="a")
    assert resultado.hopped is True
    assert transporte.llamadas == ["a", "b"]


def test_la_escalera_dice_por_que_no_salta():
    escalera = Ladder(
        rankings=[
            ModelRanking(model_ref="a", band=Band.A, source="manual"),
            ModelRanking(model_ref="b", band=Band.A, source="manual"),
        ],
        health={},
    )
    decision = escalera.next_model_after_failure("a", FailureKind.INVALID_REQUEST)
    assert decision.should_hop is False
    assert decision.next_model is None
    assert "petición" in decision.reason
