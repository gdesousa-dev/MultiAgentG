"""MultiAgentG — local code-execution agent driven by a remote model brain."""

import tomllib
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version
from pathlib import Path

_DISTRIBUTION_NAME = "multiagentg"
_UNKNOWN_VERSION = "0+unknown"
_SOURCE_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _source_tree_version(pyproject: Path) -> str | None:
    """La versión de `pyproject.toml` si este paquete corre desde su árbol.

    Un editable instalado antes de subir la versión conserva los metadatos
    viejos (6.2.51 frente a 6.2.56); dentro del árbol de fuentes el fichero
    es la verdad. Un pyproject de otro proyecto no cuenta.
    """
    try:
        project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    except OSError, ValueError, KeyError, TypeError:
        return None
    if not isinstance(project, dict) or project.get("name") != _DISTRIBUTION_NAME:
        return None
    declared = project.get("version")
    return declared if isinstance(declared, str) and declared else None


def _resolve_version(pyproject: Path = _SOURCE_PYPROJECT) -> str:
    """Return the product version.

    Single source of truth: `pyproject.toml`. Running from the source tree it
    is read directly; installed as a wheel there is no pyproject next to the
    package and the distribution metadata (built from it) is used. A
    hard-coded string here drifts, so without either source the answer is
    `0+unknown`, never a made-up number.
    """
    from_tree = _source_tree_version(pyproject)
    if from_tree is not None:
        return from_tree
    try:
        return _distribution_version(_DISTRIBUTION_NAME)
    except PackageNotFoundError:
        return _UNKNOWN_VERSION


__version__ = _resolve_version()

__all__ = ["__version__"]
