"""HookGate sobre hooks.toml del state dir (infrastructure).

La clase vive junto a la lectura de hooks.toml, en `agent_server.mag_api`: el
montaje del servidor la necesita para gobernar `/v1` y este paquete ya depende
de `agent_server`, así que definirla aquí y pedirla desde allí sería un ciclo
entre componentes (R5). Esto es su nombre público en el paquete de hooks.
"""

from multiagentg.infrastructure.agent_server.mag_api import TomlHookGate

__all__ = ["TomlHookGate"]
