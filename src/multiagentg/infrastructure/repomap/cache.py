"""La caché de símbolos en disco: sqlite con JSON detrás del puerto `TagCache`.

El núcleo pide una caché y no sabe qué hay detrás; aquí hay un fichero sqlite
en un directorio del repo que se mapea, con la política de fallos traducida a
`TagCacheError` para que quien la usa no tenga que conocer sqlite (R4).

Los valores se guardan como JSON, no con pickle (P-100): la caché vive dentro
del repo, donde el agente o un repo clonado pueden escribir, y leer un pickle
plantado ejecuta código (PYSEC-2026-2447, la de `diskcache`, que es lo que
había antes). Leer JSON no ejecuta nada. Las `Tag` del núcleo se codifican
como `{"__tag__": [...]}` y vuelven como `Tag`.
"""

import json
import logging
import shutil
import sqlite3
import threading
from pathlib import Path
from types import TracebackType
from typing import Any

from multiagentg.application.repomap.repomap import Tag
from multiagentg.application.repomap.sources import TagCacheError

LOGGER = logging.getLogger(__name__)

#: Versión del formato de la caché: cambia cuando cambia lo que se guarda, para
#: que una caché vieja no se lea como nueva, y también cuando cambian las consultas
#: de etiquetas, porque una entrada vale mientras no cambie el fichero. La 3 tiene
#: las etiquetas de las consultas propias; la 2 era JSON en sqlite con las de
#: antes; la 1 era `diskcache` con pickle y no se vuelve a abrir.
CACHE_VERSION = 3

#: El directorio de la caché, dentro del repo que se mapea.
CACHE_DIR = f".multiagentg.repomap.v{CACHE_VERSION}"

#: El fichero sqlite dentro del directorio.
CACHE_FILE = "tags.sqlite3"

#: Los fallos de sqlite y de disco, y los de un valor que no es JSON válido.
CACHE_ERRORS = (sqlite3.OperationalError, sqlite3.DatabaseError, OSError)
_ERRORES_DE_VALOR = (ValueError, TypeError, UnicodeDecodeError)


def _codificar(valor: Any) -> Any:
    if isinstance(valor, Tag):
        return {"__tag__": [_codificar(campo) for campo in valor]}
    if isinstance(valor, dict):
        return {str(k): _codificar(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_codificar(v) for v in valor]
    return valor


def _decodificar(objeto: dict) -> Any:
    if set(objeto) == {"__tag__"}:
        return Tag(*objeto["__tag__"])
    return objeto


class DiskTagCache:
    """`TagCache` sobre sqlite: la clave es el fichero, el valor sus etiquetas.

    Por defecto la caché vive dentro del repo que se mapea. Eso tiene un efecto
    que conviene conocer: si la lista de ficheros sale de recorrer el disco en
    vez de salir de git, la propia caché aparece en el mapa. `cache_dir` existe
    para ponerla en otro sitio; el núcleo no se entera ni de una cosa ni de la
    otra.

    Quien crea el adaptador es dueño de su conexión: debe usarlo con `with`
    o llamar a `close()` en un `finally`. RepoMap solo recibe una caché prestada.
    Una sola conexión, compartida entre hilos bajo un cerrojo.
    """

    def __init__(self, root: str | Path, cache_dir: str | Path | None = None) -> None:
        self.root = Path(root)
        self.path = Path(cache_dir) if cache_dir is not None else self.root / CACHE_DIR
        self._cerrojo = threading.Lock()
        self._conexion = self._abrir()

    def _abrir(self) -> sqlite3.Connection:
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            conexion = sqlite3.connect(
                self.path / CACHE_FILE, check_same_thread=False, timeout=30
            )
            conexion.execute(
                "CREATE TABLE IF NOT EXISTS tags (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            conexion.commit()
            return conexion
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def close(self) -> None:
        """Cierra la conexión sin borrar los datos persistidos."""
        try:
            with self._cerrojo:
                self._conexion.close()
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
            with self._cerrojo:
                fila = self._conexion.execute(
                    "SELECT value FROM tags WHERE key = ?", (key,)
                ).fetchone()
            if fila is None:
                return None
            crudo = fila[0]
            if not isinstance(crudo, str):
                raise ValueError("valor de la caché que no es texto JSON")
            return json.loads(crudo, object_hook=_decodificar)
        except CACHE_ERRORS + _ERRORES_DE_VALOR as err:
            raise TagCacheError(str(err)) from err

    def __getitem__(self, key: str) -> Any:
        valor = self.get(key)
        if valor is None:
            raise KeyError(key)
        return valor

    def __setitem__(self, key: str, value: Any) -> None:
        try:
            texto = json.dumps(_codificar(value))
            with self._cerrojo:
                self._conexion.execute(
                    "INSERT OR REPLACE INTO tags (key, value) VALUES (?, ?)",
                    (key, texto),
                )
                self._conexion.commit()
        except CACHE_ERRORS + _ERRORES_DE_VALOR as err:
            raise TagCacheError(str(err)) from err

    def __len__(self) -> int:
        try:
            with self._cerrojo:
                return self._conexion.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err

    def recreate(self) -> "DiskTagCache":
        """Reinicia el almacenamiento sin cambiar el dueño de su ciclo de vida.

        Devolver otro adaptador dejaría la nueva conexión fuera del `with` que
        posee esta instancia: al recuperarse del error volvería a fugar sqlite.
        """
        try:
            with self._cerrojo:
                self._conexion.close()
            if self.path.exists():
                shutil.rmtree(self.path)
        except CACHE_ERRORS as err:
            raise TagCacheError(str(err)) from err
        self._conexion = self._abrir()
        return self
