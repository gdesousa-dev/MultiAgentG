"""Plugins of the vendored SDK, loaded behind the gate (P-122).

The vendored SDK ships a plugin system —a directory with a manifest, skills,
commands, MCP servers and executable hooks— and nothing in this product loaded
it: a plugin dropped anywhere simply never ran. This package loads it, and
loads it *behind the gate*, which is the whole difference:

- nothing runs unless `plugins.toml` of the state directory declares it: a
  directory nobody declared is discovered and listed, and every hook it exposes
  is refused with its reason;
- the declaration says which hooks the plugin exposes and in which mode, so a
  plugin never gets more than it declares: a hook the manifest omits does not
  run, and the refusal says why;
- the hook that does run keeps the semantics that already exist —
  `application.hooks.HOOKS` are the four points of the turn, `MODOS` the three
  modes and `sentido_de_hook` what a point in a mode does (P-043) — and its
  command goes through the same execution gate (`gate_ejecucion.autorizar_comando`
  with `ORIGEN_HOOK`) that every other command surface already goes through, so
  there is no second hook semantics and no second execution gate.

Nothing here is invented for it: the environment configuration follows the
`MAG_*` pattern of `infrastructure/automatizaciones/config.py`, the manifest is
read from the state directory the way `mag_api.leer_agentes` reads
`agents.toml`, and the vendored tree is put on `sys.path` with
`headless._vendor_root()` and imported in the order
`automatizaciones.servicio.preparar_vendor` fixes.
"""

from multiagentg.infrastructure.plugins.cargador import (
    HookCargado,
    PluginCargado,
    PluginNoCargable,
    cargar,
)
from multiagentg.infrastructure.plugins.config import (
    CARPETA,
    FICHERO,
    PREFIJO,
    Topes,
    activado,
    carpeta,
    ruta_del_manifiesto,
)
from multiagentg.infrastructure.plugins.manifiesto import (
    CAMPOS,
    PluginDeclarado,
    PluginNoDeclarado,
    declarado,
    es_fuente_local,
)
from multiagentg.infrastructure.plugins.puerta import (
    Decision,
    HookEjecutado,
    Veredicto,
    ejecutar_hook,
    sentido_declarado,
    verificar_plugin,
)
from multiagentg.infrastructure.plugins.recarga import (
    Registro,
    Vigente,
    huella_de,
    registro_del_proceso,
)
from multiagentg.infrastructure.plugins.registro import (
    Cargado,
    Resultado,
    cargar_declarados,
)

__all__ = [
    "CAMPOS",
    "CARPETA",
    "FICHERO",
    "PREFIJO",
    "Cargado",
    "Decision",
    "HookCargado",
    "HookEjecutado",
    "PluginCargado",
    "PluginDeclarado",
    "PluginNoCargable",
    "PluginNoDeclarado",
    "Registro",
    "Resultado",
    "Topes",
    "Veredicto",
    "Vigente",
    "activado",
    "cargar",
    "cargar_declarados",
    "carpeta",
    "declarado",
    "ejecutar_hook",
    "es_fuente_local",
    "huella_de",
    "registro_del_proceso",
    "ruta_del_manifiesto",
    "sentido_declarado",
    "verificar_plugin",
]
