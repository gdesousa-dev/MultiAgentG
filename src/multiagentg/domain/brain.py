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
class BrainModel:
    id: str
    enabled: bool
    status: str
    origen: str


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


def modelos_activos(perfil: BrainProfile) -> list[str]:
    """Ids usables: el modelo único legacy o los enabled del bloque models."""
    if not perfil.models:
        return [perfil.model]
    return [m.id for m in perfil.models if m.enabled]
