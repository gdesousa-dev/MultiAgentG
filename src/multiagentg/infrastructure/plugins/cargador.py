"""Loading a plugin from the vendored SDK, from disk and without the network (P-122).

The vendored SDK owns the plugin format: the manifest in `.claude-plugin/`
(or `.plugin/`), `hooks/hooks.json`, `commands/`, `agents/`, `skills/` and
`.mcp.json`. Reading it here would mean a second, drifting copy of a format the
SDK already parses, so this module reads it through the SDK and keeps to itself
only what mag needs: the name, the version, the path and the hooks.

Four things it does NOT do, all on purpose:

- it does not read the rest of the plugin. The SDK's own `Plugin.load` also
  opens skills, commands, agents and `.mcp.json`, and nothing here uses them.
  The last one is expanded with the environment of this process, and an invalid
  server is logged with the value inside, so a folder nobody declared could put
  a key in the log. Only the manifest and the hooks are asked for;
- it does not fetch. `Plugin.fetch` would clone a repository or download a
  marketplace plugin; a plugin comes from the folder the owner put it in and
  from nowhere else (`registro` refuses a remote source before arriving here);
- it does not run anything. Loading is in-memory: the hooks come out as
  declarations, and running them is `puerta.ejecutar_hook`, behind the gate;
- it does not import the vendored tree at import time. The SDK has a known
  import cycle that `automatizaciones.servicio.preparar_vendor` breaks by
  importing four modules in order, and it only goes on `sys.path` if the
  materialized tree is there (the two candidates of `raiz_vendida`, the same
  ones `mag server` uses). If it is not, the reason travels: a plugin is not run
  because its loader is missing.
"""

import importlib
import logging
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from multiagentg.infrastructure.plugins.descubrimiento import legible
from multiagentg.infrastructure.plugins.entries import Origin, PluginEntries

#: The modules imported in this order before touching the plugin subsystem, the
#: same order `infrastructure/automatizaciones/servicio.py:56` fixes (measured:
#: any other order ends in the `FinishAction` circular import).
ORDEN_DEL_SDK = (
    "openhands.sdk.agent",
    "openhands.sdk.event",
    "openhands.sdk.llm",
    "openhands.sdk.tool",
)

#: The fields of the vendored hook configuration, in the order the SDK declares
#: them. They are read by name and not imported, so this module needs nothing
#: from `openhands.sdk.hooks` at import time.
EVENTOS = (
    "pre_tool_use",
    "post_tool_use",
    "user_prompt_submit",
    "session_start",
    "session_end",
    "stop",
)

#: The loggers of the SDK that quote a plugin's files while the two pieces of it
#: are read: what they say goes to the log and to the terminal.
REGISTROS_DEL_SDK = (
    "openhands.sdk.hooks.config",
    "openhands.sdk.plugin.format.base",
    "openhands.sdk.plugin.format.claude_code",
)


class PluginNoCargable(ValueError):
    """A plugin that cannot be loaded; the reason travels in the message."""


@dataclass(frozen=True, slots=True)
class HookCargado:
    """One hook as the plugin declares it, before any decision.

    `evento` is the vendored name (`PreToolUse`, `SessionEnd`, ...); which point
    of the turn it belongs to is the gate's question, not the loader's
    (`puerta.EVENTO_A_PUNTO`). `definicion` is the vendored `HookDefinition`
    object, kept because running the hook goes through the vendored executor
    and not through a copy of it.
    """

    evento: str
    tipo: str
    comando: str
    nombre: str
    definicion: Any = field(repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class PluginCargado:
    """What was read from disk, with nothing of it decided yet.

    `entries` are the files of its server, TUI and RPC parts, resolved and never
    opened (`entries`). `cargar` does not fill it: whoever knows where the plugin
    came from does (`registro.cargador_de`).
    """

    name: str
    version: str
    path: str
    hooks: tuple[HookCargado, ...] = ()
    entries: PluginEntries | None = None


def raiz_vendida() -> Path | None:
    """The vendored tree on disk, or None if it is not materialized.

    The two candidates are the ones every other door of this product uses: the
    `_vendor` the wheel packs inside itself first, then the `vendor/` of a
    source checkout. The search lives here, and is not imported from
    `agent_server.headless`, because this package hangs from that component:
    importing it back would close a cycle between components (R5 of
    `mag capas`). Two candidates are not a mechanism worth sharing.
    """
    base = Path(__file__).resolve()
    empaquetado = base.parents[2] / "_vendor"
    if (empaquetado / "openhands").is_dir():
        return empaquetado
    for parent in base.parents:
        candidate = parent / "vendor"
        if (candidate / "openhands").is_dir():
            return candidate
    return None


def _sdk_en_path() -> None:
    """The vendored tree on `sys.path`, the same thing `mag server` does."""
    import sys

    vendor = raiz_vendida()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))


def _modulo(nombre: str) -> Any:
    """A module of the vendored SDK, imported on demand and in order.

    Imported by name and not with an `import` statement for the same reason
    `gate_mensajes.py:167` does it: the tree is vendorized, so the analyzer does
    not resolve it, and the import only exists when a plugin is actually loaded.
    """
    _sdk_en_path()
    for modulo in ORDEN_DEL_SDK:
        importlib.import_module(modulo)
    return importlib.import_module(nombre)


def _sin_controles(registro: logging.LogRecord) -> bool:
    """Leave the record with its text escaped: a plugin cannot write a log line."""
    registro.msg = legible(registro.getMessage())
    registro.args = ()
    return True


def _hooks(configuracion: Any) -> tuple[HookCargado, ...]:
    """The hooks of the vendored configuration, in event order.

    A `HookConfig` with no hooks at all is normal (a plugin that only carries
    skills): it yields nothing, and the gate says so instead of inventing one.
    """
    if configuracion is None:
        return ()
    hooks: list[HookCargado] = []
    for evento in EVENTOS:
        for matcher in getattr(configuracion, evento, None) or ():
            for definicion in getattr(matcher, "hooks", None) or ():
                tipo = getattr(definicion, "type", None)
                valor = getattr(tipo, "value", tipo)
                hooks.append(
                    HookCargado(
                        evento=evento,
                        tipo=str(valor or ""),
                        comando=str(getattr(definicion, "command", "") or ""),
                        nombre=str(getattr(definicion, "name", "") or ""),
                        definicion=definicion,
                    )
                )
    return tuple(hooks)


def _imprimible(texto: str) -> str:
    """A reason as it can be read, or the kind of credential it carries.

    The same rule the CLI print, the MCP memory write and the budget obey
    (`domain.secretos.hallazgos`): the answer names the kinds and never repeats
    the value, so a validation error that quotes a hook's command does not turn
    a message into a copy of the file.
    """
    from multiagentg.domain.secretos import hallazgos

    vistos = hallazgos(texto)
    if vistos:
        return "<hidden value: " + " or ".join(vistos) + ">"
    return texto


def cargar(ruta: Path) -> PluginCargado:
    """Read the manifest and the hooks of the plugin in `ruta` with the SDK.

    A directory that does not exist, a manifest that does not parse, a
    `hooks.json` that is not valid or a directory without any recognized format
    is a `PluginNoCargable` with its reason: the gate refuses it, and nothing of
    it runs. There is no path where an unreadable plugin is adopted.
    """
    if not ruta.is_dir():
        raise PluginNoCargable(f"la carpeta del plugin {ruta.name!r} no existe")
    vendor = raiz_vendida()
    if vendor is None:
        raise PluginNoCargable(
            "el árbol vendido no está materializado: no hay quien lea el plugin"
        )
    modulo = _modulo("openhands.sdk.plugin.format")
    for nombre in REGISTROS_DEL_SDK:
        logging.getLogger(nombre).addFilter(_sin_controles)
    try:
        carpeta = ruta.resolve()
        formato = modulo.detect_format(carpeta)
        manifiesto = formato.load_manifest(carpeta)
        configuracion = formato.load_hooks(carpeta)
    except Exception as e:
        # Whatever the SDK raises —a manifest that is not JSON, a `hooks.json`
        # that does not validate, a format nobody recognizes— its reason travels
        # in the refusal, because that reason is what a developer needs to fix
        # the file. What never travels is the folder it is in (the plugin is
        # named, not located) and what its text may carry: the rule is the
        # product's (`domain.secretos.hallazgos`), so the answer names the KIND
        # of credential it found instead of repeating the value.
        raise PluginNoCargable(
            f"el plugin {ruta.name!r} no se pudo cargar: {type(e).__name__}: "
            f"{_imprimible(str(e))}"
        ) from e
    return PluginCargado(
        name=str(getattr(manifiesto, "name", "") or ruta.name),
        version=str(getattr(manifiesto, "version", "") or ""),
        path=str(ruta),
        hooks=_hooks(configuracion),
    )


def tomar_fichero(ruta: Path, nombre: str, origin: Origin) -> PluginCargado:
    """The plugin of a direct file, from what its folder says and nothing else.

    `ruta` is the real file. Neither the SDK nor this module opens it, so there
    is no version and no hook, and `nombre` is only the key it is listed by: the
    id of the plugin is inside the file, for whoever runs it to read.
    """
    try:
        regular = stat.S_ISREG(os.lstat(ruta).st_mode)
    except OSError:
        regular = False
    if not regular:
        raise PluginNoCargable(f"el fichero del plugin {nombre!r} ya no está")
    return PluginCargado(
        name=nombre,
        version="",
        path=str(ruta),
        entries=PluginEntries(package=ruta, server=ruta, origin=origin),
    )
