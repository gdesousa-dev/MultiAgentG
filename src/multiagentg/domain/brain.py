"""Dato puro de perfiles de cerebro (domain: sin I/O, sin imports de capas)."""

import re
from dataclasses import dataclass

PROFILE_NAME = re.compile(r"[a-z0-9_-]{1,32}")
BRAIN_KINDS = ("local", "openai_compatible")
MODEL_STATUS = ("active", "beta", "deprecated")

# Límites por defecto de cada llamada al cerebro (P-033). Sin ellos litellm
# espera hasta 6000 s y no acota la salida. Se cambian por perfil en
# brains.toml (`timeout_s`, `max_tokens`).
#
# - timeout_s: segundos que se espera la respuesta de UNA llamada. 300 s da
#   margen a un modelo local que carga en frío y genera despacio; el cliente
#   HTTP puede reintentar hasta 2 veces por su cuenta, así que el peor caso por
#   perfil ronda 3 veces este valor.
# - max_tokens: tope de tokens generados por llamada (defecto conservador: si
#   un modelo de razonamiento queda corto, se sube en su perfil).
TIMEOUT_S_DEFECTO = 300.0
MAX_TOKENS_DEFECTO = 4096

# Ventana de contexto más pequeña que el servidor vendido acepta para el LLM
# del agente: su LLM rechaza una menor salvo que el proceso arranque con
# ALLOW_SHORT_CONTEXT_WINDOWS (medido en su validador).mag no declara una
# ventana por defecto porque no la conoce: un perfil que no la declara se
# queda como hasta ahora, y uno que la declara por debajo de este suelo es un
# error de configuración, no un perfil válido.
CONTEXTO_MINIMO = 16384


@dataclass(frozen=True, slots=True)
class Price:
    """The price a profile declares for one of its models, per million tokens.

    Money is only shown with a price someone wrote down: there is no price
    table in this repo and none is inferred from a model name, because a name
    says nothing about what a provider charges for it today. So a profile
    without a declared price counts tokens and says that it has no price,
    rather than showing a number nobody measured.
    """

    input_per_million: float
    output_per_million: float


@dataclass(frozen=True, slots=True)
class BrainModel:
    id: str
    enabled: bool
    status: str
    origen: str
    #: El precio declarado de este modelo, o None si el perfil no lo declara.
    #: Solo con él se puede hablar de dinero (P-115).
    price: Price | None = None


@dataclass(frozen=True, slots=True)
class BrainProfile:
    name: str
    kind: str
    base_url: str
    model: str
    band: str
    api_key_env: str
    models: tuple[BrainModel, ...] = ()
    timeout_s: float = TIMEOUT_S_DEFECTO
    max_tokens: int = MAX_TOKENS_DEFECTO
    #: Ventana de contexto del cerebro, en tokens de entrada, cuando se conoce.
    #: No es `max_tokens` (ese es el tope de salida): es lo que el agente puede
    #: mandar sin salirse de la ventana, y es lo que el condensador de
    #: contexto del servidor vendido necesita para resumir a tiempo (P-119).
    contexto_tokens: int | None = None
    #: El precio declarado del perfil, para el perfil de un solo modelo (el de
    #: `model = "..."` sin bloque `models`). Con bloque `models` el precio es
    #: de cada modelo: uno solo para todos sería un número inventado (P-115).
    price: Price | None = None


def price_of(perfil: BrainProfile, modelo: str) -> Price | None:
    """El precio declarado de `modelo` dentro de `perfil`, o None si no hay.

    El precio es del modelo, no del perfil: un perfil con varios modelos a
    precios distintos no puede heredar uno solo. Sin bloque `models` el perfil
    declara el de su modelo único, que es el que contestará.
    """
    for entrada in perfil.models:
        if entrada.id == modelo:
            return entrada.price
    if not perfil.models and modelo == perfil.model:
        return perfil.price
    return None


def modelos_activos(perfil: BrainProfile) -> list[str]:
    """Ids usables: el modelo único legacy o los enabled del bloque models."""
    if not perfil.models:
        return [perfil.model]
    return [m.id for m in perfil.models if m.enabled]
