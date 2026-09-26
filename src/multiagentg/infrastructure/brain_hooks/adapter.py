"""HookGate sobre hooks.toml del state dir (infrastructure)."""

from multiagentg.infrastructure.agent_server.mag_api import modo_hook


class TomlHookGate:
    def modo(self, nombre: str) -> str:
        return modo_hook(nombre)
