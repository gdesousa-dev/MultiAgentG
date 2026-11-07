"""Que otro proceso del mismo usuario no pueda leer la memoria ni el entorno del servidor.

`mag server` lleva el token de sesión en su entorno (`MAG_AUTH_TOKEN`) y el agente
ejecuta comandos como el mismo usuario: con el modo `bypass`, `cat
/proc/<pid>/environ` devolvía el token (P-075). La puerta de ejecución ya niega
nombrar esas rutas; esto cierra la lectura en el propio núcleo para lo que la
puerta no ve (un script que arma la ruta al ejecutar).

En Linux, `prctl(PR_SET_DUMPABLE, 0)` marca el proceso como no volcable: sus ficheros
de `/proc/<pid>/` (`environ`, `mem`, `maps`, `fd`…) pasan a ser del superusuario y
otro proceso del mismo usuario, sin `CAP_SYS_PTRACE`, ya no los abre. También
impide adjuntar un depurador y los volcados de memoria. NO cubre `cmdline`, que es
legible por todos siempre (`ps -o args=`): por eso el token no se da por la línea
de órdenes (su flag se retiró, P-092) y solo entra por
`MAG_AUTH_TOKEN` o por el fichero protegido del estado; ni los procesos
que el servidor lanza (al ejecutar otro programa el indicador vuelve a su valor
normal, y esos no llevan el token: el bash del agente no hereda `MAG_*`).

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
