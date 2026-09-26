"""Dato puro de perfiles de cerebro (domain: sin I/O, sin imports de capas)."""

import re
from dataclasses import dataclass

PROFILE_NAME = re.compile(r"[a-z0-9_-]{1,32}")
BRAIN_KINDS = ("local", "openai_compatible")
MODEL_STATUS = ("active", "beta", "deprecated")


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


def modelos_activos(perfil: BrainProfile) -> list[str]:
    """Ids usables: el modelo único legacy o los enabled del bloque models."""
    if not perfil.models:
        return [perfil.model]
    return [m.id for m in perfil.models if m.enabled]
