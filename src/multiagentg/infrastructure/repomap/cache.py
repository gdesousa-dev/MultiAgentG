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
    """`TagCache` sobre `diskcache`: la clave es el fichero, el valor sus etiquetas."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.path = self.root / CACHE_DIR
        try:
            self._cache: Cache = Cache(self.path)
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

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
        """Cierra, borra el directorio y abre una caché nueva en el mismo sitio."""
        try:
            self._cache.close()
            if self.path.exists():
                shutil.rmtree(self.path)
            return DiskTagCache(self.root)
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err
