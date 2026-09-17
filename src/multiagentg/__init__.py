"""MultiAgentG — local code-execution agent driven by a remote model brain."""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version

_DISTRIBUTION_NAME = "multiagentg"
_UNKNOWN_VERSION = "0+unknown"


def _resolve_version() -> str:
    """Return the installed distribution version.

    Reading the packaging metadata keeps a single source of truth: `pyproject.toml`.
    A hard-coded string here drifts, and this repository already carries the
    upstream version number in its contract tests.
    """
    try:
        return _distribution_version(_DISTRIBUTION_NAME)
    except PackageNotFoundError:
        return _UNKNOWN_VERSION


__version__ = _resolve_version()

__all__ = ["__version__"]
