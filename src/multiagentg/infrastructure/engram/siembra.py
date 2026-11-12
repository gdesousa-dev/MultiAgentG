"""Engram in the agent's own tool list, behind the configuration (P-121).

The agent takes its external capabilities from the MCP servers of the vendored
settings (`agent_settings.mcp_config`): that is where a memory server belongs,
and its tools then reach the conversation with the names the gate already
knows (`mcp:engram:mem_save`, P-042). The LLM is seeded the same way, through
the same settings store (`agent_server.llm_agente`): one pattern, not two.

This module is the ONLY writer of the `engram` entry:

- with nothing configured it writes nothing and says so —the agent simply has
  no memory tools, and the product is whole without them;
- an `engram` entry that is already there (the owner's own, put in by hand or
  by the interface) is not overwritten;
- it never raises: a bad Engram configuration is logged and reported, it does
  not stop the server from starting. Engram is a capability, not a dependency.

The vendor is imported lazily, inside the call: this module loads and is tested
without it.
"""

import logging

from multiagentg.infrastructure.engram.config import (
    SERVIDOR,
    ConfigEngram,
    ConfigEngramInvalida,
    warm_up_sdk,
)

log = logging.getLogger(__name__)

SEMBRADO = "sembrado"
YA_CONFIGURADO = "ya configurado"
SIN_CONFIGURAR = "sin configurar"


def sembrar(config, entorno=None) -> str:
    """Seed the Engram MCP server into the vendored settings, if it is configured.

    `config` is the vendor's configuration object (or None: the settings store
    then comes from the environment). The answer is one of `SEMBRADO`,
    `YA_CONFIGURADO`, `SIN_CONFIGURAR` or `sin sembrar: <motivo>`.
    """
    try:
        ajuste = ConfigEngram.desde_entorno(entorno)
    except ConfigEngramInvalida as exc:
        log.warning("Engram is configured wrong, it was not seeded: %s", exc)
        return f"sin sembrar: {exc}"
    if not ajuste.configurada:
        return SIN_CONFIGURAR
    try:
        return _escribir(config, ajuste)
    except Exception as exc:
        log.warning("Engram could not be seeded: %s", type(exc).__name__)
        return f"sin sembrar: {type(exc).__name__}"


def _escribir(config, ajuste: ConfigEngram) -> str:
    """The `engram` entry of `mcp_config`, without touching an existing one."""
    servidor = ajuste.servidor_mcp()
    warm_up_sdk()
    from openhands.agent_server.persistence import get_settings_store

    escrito = False

    def actualizar(ajustes):
        nonlocal escrito
        existentes = dict(getattr(ajustes.agent_settings, "mcp_config", None) or {})
        if SERVIDOR in existentes:
            return ajustes
        existentes[SERVIDOR] = servidor
        ajustes.agent_settings = ajustes.agent_settings.model_copy(
            update={"mcp_config": existentes}
        )
        escrito = True
        return ajustes

    get_settings_store(config).update(actualizar)
    return SEMBRADO if escrito else YA_CONFIGURADO
