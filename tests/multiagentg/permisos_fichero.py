"""Ayuda de los tests: los permisos de un fichero, iguales en Linux y en Windows."""

import os
import stat
from pathlib import Path


def solo_del_dueno(ruta: Path) -> bool:
    """Ni el grupo ni los demás leen ni escriben el fichero.

    En Windows los bits de modo no dicen quién lee (lo decide la ACL de la
    carpeta del usuario), así que allí solo se comprueba que el fichero existe.
    """
    if os.name == "nt":
        return ruta.is_file()
    return stat.S_IMODE(ruta.stat().st_mode) & 0o077 == 0
