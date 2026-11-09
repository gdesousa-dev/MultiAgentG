"""Que otro proceso del mismo usuario no pueda leer la memoria ni el entorno del servidor.

`mag server` lleva el token de sesión en su entorno solo en compatibilidad con
lanzadores antiguos (`scripts/verify.py`, el humo de `scripts/install-mag.ps1`):
desde P-075 entra por el canal privado y el entorno no lo lleva. Pero el
servidor tiene en su entorno otras cosas que el agente ejecutando comandos como
este mismo usuario no debe poder copiar: la clave que cifra los secretos del
vendor (`OH_SECRET_KEY`, que descifra las claves de los proveedores en disco) y
las propias claves. Con el modo `bypass`, `cat /proc/<pid>/environ` las
devolvía (P-075).

En Linux, `prctl(PR_SET_DUMPABLE, 0)` marca el proceso como no volcable: sus ficheros
de `/proc/<pid>/` (`environ`, `mem`, `maps`, `fd`…) pasan a ser del superusuario y
otro proceso del mismo usuario, sin `CAP_SYS_PTRACE`, ya no los abre. También
impide adjuntar un depurador y los volcados de memoria. NO cubre `cmdline`, que es
legible por todos siempre (`ps -o args=`): por eso el token no se da por la línea
de órdenes (su flag se retiró, P-092). Ni los procesos
que el servidor lanza lo heredan (al ejecutar otro programa el indicador vuelve a su valor
normal, y esos no llevan `MAG_*`: el bash del agente no hereda esas variables).

En otras plataformas no hace nada: Windows no tiene `/proc`, y sus procesos no
exponen el entorno a otro proceso del mismo usuario por un fichero.
"""

import ctypes
import sys

__all__ = ["no_volcable"]

_PR_GET_DUMPABLE = 3
_PR_SET_DUMPABLE = 4


def no_volcable() -> bool:
    """Marca este proceso como no volcable (solo Linux); True si quedó aplicado.

    Devuelve False, sin lanzar, en otras plataformas o si el núcleo no lo admite
    (quien llama decide si avisar: en Linux es raro y vale un aviso).
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4
        libc.prctl.restype = ctypes.c_int
        if libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
            return False
        return libc.prctl(_PR_GET_DUMPABLE, 0, 0, 0, 0) == 0
    except OSError, AttributeError:
        return False
