# Adaptador del puerto TagCache (nuestro): `diskcache` en un directorio del
# repo. El componente abría la caché dentro del propio mapa; aquí el núcleo no
# toca disco (R4). Ver NOTICES.md.

"""La caché de símbolos en disco: `diskcache` detrás del puerto `TagCache`.

El núcleo pide una caché y no sabe qué hay detrás; aquí hay sqlite en un
directorio del repo que se mapea, con la política de fallos traducida a
`TagCacheError` para que quien la usa no tenga que conocer sqlite (R4).
"""

import logging
import shutil
import sqlite3
from pathlib import Path
from types import TracebackType
from typing import Any

from diskcache import Cache

from multiagentg.application.repomap.sources import TagCacheError

LOGGER = logging.getLogger(__name__)

#: Versión del formato de la caché: cambia cuando cambia lo que se guarda, para
#: que una caché vieja no se lea como nueva. El componente hacía lo mismo.
CACHE_VERSION = 1

#: El directorio de la caché, dentro del repo que se mapea.
CACHE_DIR = f".multiagentg.repomap.v{CACHE_VERSION}"

#: Los fallos de `diskcache`, que es sqlite por debajo.
CACHE_ERRORS = (sqlite3.OperationalError, sqlite3.DatabaseError, OSError)


class DiskTagCache:
    """`TagCache` sobre `diskcache`: la clave es el fichero, el valor sus etiquetas.

    Por defecto la caché vive dentro del repo que se mapea, como en el componente
    (aider la pone en `.aider.tags.cache.v3/`). Eso tiene un efecto que conviene
    conocer: si la lista de ficheros sale de recorrer el disco en vez de salir de
    git, la propia caché aparece en el mapa. `cache_dir` existe para ponerla en
    otro sitio; el núcleo no se entera ni de una cosa ni de la otra.

    Quien crea el adaptador es dueño de su conexión: debe usarlo con `with`
    o llamar a `close()` en un `finally`. RepoMap solo recibe una caché prestada.
    El cierre afecta al hilo actual, como en diskcache; cada hilo debe cerrar
    las conexiones que abra.
    """

    def __init__(self, root: str | Path, cache_dir: str | Path | None = None) -> None:
        self.root = Path(root)
        self.path = Path(cache_dir) if cache_dir is not None else self.root / CACHE_DIR
        try:
            self._cache: Cache = Cache(self.path)
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def close(self) -> None:
        """Cierra la conexión del hilo actual sin borrar los datos persistidos."""
        try:
            self._cache.close()
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def __enter__(self) -> "DiskTagCache":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def get(self, key: str) -> Any:
        """El valor de `key`, o None si no está."""
        try:
            return self._cache.get(key)
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def __getitem__(self, key: str) -> Any:
        try:
            return self._cache[key]
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def __setitem__(self, key: str, value: Any) -> None:
        try:
            self._cache[key] = value
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def __len__(self) -> int:
        try:
            return len(self._cache)
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def recreate(self) -> "DiskTagCache":
        """Reinicia el almacenamiento sin cambiar el dueño de su ciclo de vida.

        Devolver otro adaptador dejaría la nueva conexión fuera del `with` que
        posee esta instancia: al recuperarse del error volvería a fugar sqlite.
        """
        try:
            self._cache.close()
            if self.path.exists():
                shutil.rmtree(self.path)
            self._cache = Cache(self.path)
            return self
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err
