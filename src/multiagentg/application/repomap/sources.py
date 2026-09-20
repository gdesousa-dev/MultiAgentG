# Puertos del paquete repomap (nuestros): lo que el componente recibía del CLI
# de aider (`io`, `main_model`) y la caché que abría él mismo con `diskcache`.
# Sus adaptadores están en infrastructure/repomap/. Ver NOTICES.md.

"""De dónde sale lo que el mapa del repo mira.

`RepoMap` nació recibiendo el `io` del CLI (leer un fichero, contar lo que pasa)
y el modelo (medir un texto en tokens), y abriendo él mismo una caché de disco
con `diskcache`. Aquí esas tres cosas son puertos: el núcleo no toca el mundo
(R4) y cada uno tiene su adaptador en `infrastructure/repomap/` (R6).
"""

from typing import Any, Protocol


class TagCacheError(Exception):
    """La caché de símbolos ha fallado.

    El componente atrapaba `sqlite3.OperationalError`, `sqlite3.DatabaseError` y
    `OSError` alrededor de cada acceso a la caché: son los fallos de `diskcache`,
    que lleva sqlite dentro. Nombrarlos aquí obligaría al núcleo a importar
    `sqlite3`, que es justo lo que R4 prohíbe; el adaptador traduce los suyos a
    este y la política de recuperación se queda arriba, que es donde se decide.
    """


class RepoIO(Protocol):
    """Lo que el componente llamaba `io`: leer un fichero y decir qué pasa."""

    def read_text(self, path: str) -> str | None:
        """El texto de `path`, o None si no se puede leer."""
        ...

    def tool_output(self, message: str) -> None:
        """Un mensaje informativo."""
        ...

    def tool_warning(self, message: str) -> None:
        """Un aviso: algo no salió, pero se puede seguir."""
        ...

    def tool_error(self, message: str) -> None:
        """Un error: esto ya no va a salir."""
        ...


class TokenCounter(Protocol):
    """Lo que el componente llamaba `main_model`: medir un texto en tokens.

    El presupuesto del mapa se cumple contra este contador, así que quien lo
    inyecta decide con qué vocabulario se mide: el modelo de turno, o una
    estimación barata cuando no hay modelo delante.
    """

    def token_count(self, text: str) -> int:
        """Cuántos tokens ocupa `text`."""
        ...


class TagCache(Protocol):
    """La caché de símbolos: fichero -> mtime y etiquetas.

    Un mapping con una operación más, `recreate()`, que es lo que el componente
    hacía a mano (borrar el directorio y abrir una caché nueva) cuando sqlite se
    quejaba. Si no puede, levanta `TagCacheError` y quien la usa decide si sigue
    con un diccionario en memoria.
    """

    def get(self, key: str) -> Any:
        """El valor de `key`, o None si no está."""
        ...

    def __getitem__(self, key: str) -> Any:
        """El valor de `key`; `KeyError` si no está."""
        ...

    def __setitem__(self, key: str, value: Any) -> None:
        """Guarda `value` bajo `key`."""
        ...

    def __len__(self) -> int:
        """Cuántas entradas hay: dice si el escaneo del repo es el primero."""
        ...

    def recreate(self) -> "TagCache":
        """Una caché nueva en el mismo sitio, vacía."""
        ...
