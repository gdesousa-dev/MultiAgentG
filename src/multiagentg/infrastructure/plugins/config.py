"""The configuration of the plugin system, from the environment (P-122).

Same pattern as `infrastructure/automatizaciones/config.py`, which is the one
this product already uses for the other vendored service: what the user can
change arrives by environment variables with a `MAG_*` prefix, each with a
prudent default and a range, and a value outside the range is an error that is
not silently corrected. Nothing here invents a second configuration mechanism.

What is NOT taken from the environment, on purpose: where the manifest lives
(`plugins.toml` of the state directory, next to `prefs.toml`, `permisos.toml`,
`hooks.toml` and `agents.toml`) and where the plugins live (the `plugins/`
folder of that same state directory). `MAG_PLUGINS_CARPETA` moves the folder,
for a checkout that keeps the plugins somewhere else, and nothing else: a
plugin outside that folder does not run, whatever the environment says.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from multiagentg.application.hooks import HOOKS

PREFIJO = "MAG_PLUGINS_"
#: `MAG_PLUGINS=0` turns the whole plugin system off: nothing is loaded.
INTERRUPTOR = "MAG_PLUGINS"
#: The folder, under the state directory, where the plugins live.
CARPETA = "plugins"
#: The manifest that declares them, in the state directory.
FICHERO = "plugins.toml"

_NO = frozenset({"0", "false", "no", "off"})


class PluginsConfigInvalida(ValueError):
    """A cap with a value that is not a number inside its range."""


@dataclass(frozen=True)
class Topes:
    """What bounds the plugins that are admitted.

    A plugin that is admitted brings skills, commands, agents and hooks; the
    first three are content this revision does not wire, and the hooks are what
    actually runs. The caps are the honest ones: how many plugins and how many
    hooks each one exposes, which is what the manifest can be asked to honor
    without talking to a model or to the network.
    """

    #: Declared plugins that are admitted at most.
    plugins_activos: int = 8
    #: Hooks a single plugin exposes at most. The ceiling is the number of
    #: points of the turn that exist (`HOOKS`): a cap above it would be asking
    #: for something the product does not have.
    hooks_por_plugin: int = 4

    def __post_init__(self) -> None:
        _en_rango("plugins_activos", self.plugins_activos, 1, 100)
        _en_rango("hooks_por_plugin", self.hooks_por_plugin, 1, len(HOOKS))


def _en_rango(nombre: str, valor: int, minimo: int, maximo: int) -> None:
    if isinstance(valor, bool) or not minimo <= valor <= maximo:
        raise PluginsConfigInvalida(
            f"{PREFIJO}{nombre}={valor!r} fuera de rango (entre {minimo} y {maximo})"
        )


def _entero(entorno: Mapping[str, str], nombre: str, defecto: int) -> int:
    crudo = entorno.get(PREFIJO + nombre)
    if crudo is None or not crudo.strip():
        return defecto
    try:
        return int(crudo.strip())
    except ValueError as e:
        raise PluginsConfigInvalida(
            f"{PREFIJO}{nombre}={crudo!r} no es un número entero"
        ) from e


def desde_entorno(entorno: Mapping[str, str] | None = None) -> Topes:
    """The caps by default with what `MAG_PLUGINS_*` says."""
    entorno = os.environ if entorno is None else entorno
    defecto = Topes()
    return Topes(
        plugins_activos=_entero(entorno, "PLUGINS_ACTIVOS", defecto.plugins_activos),
        hooks_por_plugin=_entero(entorno, "HOOKS_POR_PLUGIN", defecto.hooks_por_plugin),
    )


def activado(entorno: Mapping[str, str] | None = None) -> bool:
    """False only if `MAG_PLUGINS` says no (0, false, no, off)."""
    entorno = os.environ if entorno is None else entorno
    return entorno.get(INTERRUPTOR, "1").strip().lower() not in _NO


def estado(entorno: Mapping[str, str] | None = None) -> Path:
    """The state directory, the one the rest of the product reads."""
    from multiagentg.infrastructure import doctor

    if entorno is not None:
        override = entorno.get("MULTIAGENTG_HOME", "")
        if override:
            return Path(override).expanduser()
    return doctor.default_state_dir()


def carpeta(entorno: Mapping[str, str] | None = None) -> Path:
    """The folder where the plugins live: `plugins/` under the state directory.

    `MAG_PLUGINS_CARPETA` moves it. An absolute path is honored as given; a
    relative one is read under the state directory, so a value that tries to
    escape it (`../..`) resolves outside and is refused later by the loader,
    which only admits a plugin inside this folder.
    """
    entorno = os.environ if entorno is None else entorno
    crudo = (entorno.get(PREFIJO + "CARPETA") or "").strip()
    if not crudo:
        return estado(entorno) / CARPETA
    ruta = Path(crudo).expanduser()
    return ruta if ruta.is_absolute() else estado(entorno) / ruta


def ruta_del_manifiesto(entorno: Mapping[str, str] | None = None) -> Path:
    """`plugins.toml` of the state directory: the declared plugins."""
    return estado(entorno) / FICHERO
