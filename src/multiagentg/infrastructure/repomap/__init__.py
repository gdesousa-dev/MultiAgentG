# Puerta de los adaptadores de repomap (nuestra). Ver NOTICES.md.

"""Los adaptadores del mapa del repo: el mundo que el núcleo no toca.

`DiskTagCache` pone la caché de símbolos en disco (`diskcache`) y `DiskRepoIO`
lee los ficheros y registra lo que pasa. Los dos existen para que
`application/repomap` no importe nada que salga del proceso (R4).
"""

from multiagentg.infrastructure.repomap.cache import (
    CACHE_DIR,
    CACHE_VERSION,
    DiskTagCache,
)
from multiagentg.infrastructure.repomap.files import DiskRepoIO

__all__ = [
    "CACHE_DIR",
    "CACHE_VERSION",
    "DiskRepoIO",
    "DiskTagCache",
]
