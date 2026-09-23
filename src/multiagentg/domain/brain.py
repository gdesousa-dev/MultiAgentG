"""Dato puro de perfiles de cerebro (domain: sin I/O, sin imports de capas)."""

import re
from dataclasses import dataclass

PROFILE_NAME = re.compile(r"[a-z0-9_-]{1,32}")
BRAIN_KINDS = ("local", "openai_compatible")


@dataclass(frozen=True, slots=True)
class BrainProfile:
    name: str
    kind: str
    base_url: str
    model: str
    band: str
    api_key_env: str
