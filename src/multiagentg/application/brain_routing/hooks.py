"""Puerto de hooks de agente: allow/deny/ask por punto del turno."""

from typing import Protocol


class HookGate(Protocol):
    def modo(self, nombre: str) -> str: ...
