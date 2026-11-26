"""MCP servers configured from the product's own surfaces (P-126).

The vendored SDK reads remote MCP servers —URL, OAuth, stdio— out of
`agent_settings.mcp_config` in its own settings store, but until here no
surface of this product wrote that manifest: a remote server could only be
configured by hand-editing the vendor's JSON. This package is the door the
product owns to that same store, over the SAME stack everything else uses:

- the seeding pattern of `infrastructure/engram/siembra.py`
  (`get_settings_store().update()` over `agent_settings.mcp_config`), so an
  MCP server is configured exactly the way the product already seeds one;
- the vendor's own `openhands.sdk.mcp.config.MCPServer` model, so the
  manifest written here is the one the SDK reads, not a format of ours;
- the gate (`infrastructure/agent_server/gate_superficies.py`) and the
  identity `mcp:<server>:<tool>` of P-042
  (`domain/risk/mcp.py:nombre_mcp`): a server named from here carries a name
  the gate can already rule on;
- the destination restrictions that already exist
  (`infrastructure/brain_health/destinos.py`), instead of a second
  validation of where a server may live;
- the protected store (`infrastructure/clave_secretos.py`): the key that
  encrypts the secrets of the manifest is the one the system protects, and
  `domain/secretos.py` is the rule that keeps a credential out of every
  field that is not the secret.

No secret is written in clear: tokens travel as the vendor's `SecretStr`
and land encrypted in the settings store with `OH_SECRET_KEY`, the key this
product keeps protected (`clave_secretos`, DPAPI on Windows). Configuring
a server never contacts it: no connection is opened here, only the
destination is checked with the same resolver the brains probe uses.
"""

from multiagentg.infrastructure.mcp.configuracion import (
    McpInvalida,
    Peticion,
    Vista,
    anadir,
    listar,
    quitar,
    validar,
)

__all__ = [
    "McpInvalida",
    "Peticion",
    "Vista",
    "anadir",
    "listar",
    "quitar",
    "validar",
]
