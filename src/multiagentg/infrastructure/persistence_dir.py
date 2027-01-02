"""Where the agent's persistent store lives: ``OH_PERSISTENCE_DIR``.

Layer: infrastructure. The product reads the same variable the vendored
store reads, so the gate can name the settings file the store writes and
the user's own folders can be found. The reading rules:

- a set, non-empty value wins; ``~`` expands;
- a relative value is anchored to the folder the process started in,
  captured once at import — a later ``chdir`` must not split one state
  tree across two folders — and is warned about once per distinct value;
- without the variable, the caller's default, or ``~/.openhands``.
"""

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

#: The folder this process started in, captured once for relative values.
_ANCLA = Path.cwd()

#: Relative values already warned about, so a lookup on every decision
#: does not warn on every decision.
_avisados: set[str] = set()


def _avisar(valor: str) -> None:
    if valor not in _avisados:
        _avisados.add(valor)
        logger.warning(
            "OH_PERSISTENCE_DIR=%r is relative; anchoring it to %s. "
            "Set an absolute path.",
            valor,
            _ANCLA,
        )


def directorio_de_persistencia(default: Path | None = None) -> Path:
    """The base directory of the agent's persistent store for this process."""
    valor = os.environ.get("OH_PERSISTENCE_DIR")
    if valor:
        destino = Path(valor).expanduser()
        if not destino.is_absolute():
            _avisar(valor)
            destino = _ANCLA / destino
        return destino
    if default is not None:
        return default
    return Path.home() / ".openhands"
