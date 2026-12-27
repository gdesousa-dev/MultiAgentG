"""What a conversation of this process is offered, and who can answer it.

Layer: infrastructure. It imports no SDK at its top, so the headless run and the
ACP server can read it before the vendored tree is on the path.
"""

import os
import threading
from pathlib import Path

from multiagentg.infrastructure.automatizaciones import politica

_unanswerable: set[str] = set()
_lock = threading.Lock()


def register_unanswerable(folder: str | os.PathLike[str]) -> None:
    """Conversations in this folder have nobody to answer a question (ACP)."""
    with _lock:
        _unanswerable.add(politica.normalizar_ruta(Path(folder)))


def has_answerer(cwd: str | None) -> bool:
    """False where no person can answer: an unattended run or an ACP session."""
    if not cwd:
        return True
    with _lock:
        if politica.normalizar_ruta(Path(cwd)) in _unanswerable:
            return False
    return not politica.es_espacio_de_corrida(cwd)
