"""Transporte LiteLLM con límites, para medir (infrastructure).

Una medición manda decenas de peticiones seguidas a un mismo modelo y necesita
tres cosas que el transporte normal no pide: que ninguna se cuelgue para
siempre, que la respuesta tenga un tope de tokens (coste acotado) y que el
resultado sea reproducible. Todo entra por `complete_fn`, el parámetro que
`LiteLLMTransport` ya tiene: no se toca el transporte.
"""

import functools

import litellm

from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    LiteLLMTransport,
)


def transporte_acotado(*, timeout_s: float, max_tokens: int) -> LiteLLMTransport:
    """Un `LiteLLMTransport` con timeout, tope de tokens y temperatura 0.

    Sin reintentos ocultos: una petición es un intento, y si falla se ve. Los
    parámetros que un modelo no admita (por ejemplo la temperatura en algunos
    modelos de razonamiento) se descartan en vez de romper la petición.
    """
    litellm.suppress_debug_info = True
    complete_fn = functools.partial(
        litellm.completion,
        timeout=timeout_s,
        max_tokens=max_tokens,
        temperature=0,
        drop_params=True,
        num_retries=0,
        max_retries=0,
    )
    return LiteLLMTransport(complete_fn=complete_fn)
