# Adaptador del puerto RepoIO (nuestro): disco y logging en vez del CLI de
# aider. Ver NOTICES.md.

"""El `io` del mapa contra el disco de verdad.

El componente usaba el `InputOutput` de su CLI: leer ficheros con su propia caché y
pintar por terminal. Un agente que trabaja en segundo plano no pinta nada, así
que aquí se lee del disco y se registra por `logging`.
"""

import logging
from pathlib import Path

LOGGER = logging.getLogger(__name__)


class DiskRepoIO:
    """`RepoIO` sobre el sistema de ficheros y el `logging` estándar."""

    def read_text(self, path: str) -> str | None:
        """El texto del fichero, o None si no se puede leer.

        `errors="replace"` porque el mapa recorre ficheros que no eligió nadie:
        uno con una codificación rara no puede tumbar el mapa entero.
        """
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as err:
            LOGGER.warning("repomap: no se pudo leer %s: %s", path, err)
            return None

    def tool_output(self, message: str) -> None:
        """Un mensaje informativo del mapa."""
        LOGGER.info("repomap: %s", message)

    def tool_warning(self, message: str) -> None:
        """Un aviso del mapa."""
        LOGGER.warning("repomap: %s", message)

    def tool_error(self, message: str) -> None:
        """Un error del mapa."""
        LOGGER.error("repomap: %s", message)
