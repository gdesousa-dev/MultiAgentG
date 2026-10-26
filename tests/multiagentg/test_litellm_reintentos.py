"""El cliente litellm no reintenta por su cuenta (P-054).

Con los reintentos del cliente openai (2 por defecto), un perfil que falla llegaba
3 veces al proveedor y el peor caso de espera era 3 x `timeout_s`, sin que el
router ni el ledger de salud lo supieran. Los reintentos viven en el router (otro
cerebro de la banda) y cada intento del transporte es una sola petición.
"""

import pytest

from multiagentg.application.brain_routing.transport import TransportFailure
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [(503, FailureKind.OVERLOADED), (500, FailureKind.UPSTREAM)],
)
def test_un_fallo_del_proveedor_llega_una_sola_vez(estado, esperado):
    with ServidorFalso(responder=lambda prompt: Respuesta(estado=estado)) as servidor:
        perfil = BrainProfile("l", "local", servidor.url, "m", "A", "")
        with pytest.raises(TransportFailure) as caught:
            list(
                LiteLLMTransport().complete(
                    perfil, [{"role": "user", "content": "hi"}], None
                )
            )
        assert caught.value.kind is esperado
        assert len(servidor.chats()) == 1


def test_la_llamada_pide_cero_reintentos_al_cliente():
    visto = {}

    def falso(**kwargs):
        visto.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    list(
        LiteLLMTransport(complete_fn=falso).complete(
            BrainProfile("l", "local", "http://127.0.0.1:1/v1", "m", "A", ""), [], None
        )
    )
    assert visto["max_retries"] == 0
