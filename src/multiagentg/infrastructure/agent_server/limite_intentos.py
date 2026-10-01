"""Límite de intentos en memoria para acciones que prueban un secreto.

Tras `maximo` intentos seguidos sin acierto, se rechazan los siguientes
durante un bloqueo que se duplica con cada intento que lo supera
(`bloqueo_base_s`, 2x, 4x... hasta `bloqueo_max_s`). Un acierto lo borra todo.

El intento se cuenta al RESERVARLO, antes de saber si acierta: así una ráfaga
de peticiones simultáneas no puede colar más de `maximo` intentos mientras el
primero todavía está calculando. Los intentos rechazados por el bloqueo no
cuentan ni lo alargan.

Solo vive en memoria: reiniciar el servidor lo reinicia. Es un freno contra
adivinar la maestra por HTTP, no contra quien ya tiene el disco.
"""

import time
from collections.abc import Callable
from threading import Lock

MAXIMO_POR_DEFECTO = 5
BLOQUEO_BASE_S = 30.0
BLOQUEO_MAX_S = 900.0


class LimiteIntentos:
    def __init__(
        self,
        maximo: int = MAXIMO_POR_DEFECTO,
        bloqueo_base_s: float = BLOQUEO_BASE_S,
        bloqueo_max_s: float = BLOQUEO_MAX_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._maximo = maximo
        self._base = bloqueo_base_s
        self._techo = bloqueo_max_s
        self._reloj = reloj
        self._cerrojo = Lock()
        self._intentos = 0
        self._bloqueado_hasta = 0.0

    def reservar(self) -> float:
        """0.0 si se puede intentar (y el intento queda contado); si no, los
        segundos que faltan para poder."""
        with self._cerrojo:
            ahora = self._reloj()
            if ahora < self._bloqueado_hasta:
                return self._bloqueado_hasta - ahora
            self._intentos += 1
            if self._intentos >= self._maximo:
                espera = min(
                    self._base * 2 ** (self._intentos - self._maximo), self._techo
                )
                self._bloqueado_hasta = ahora + espera
            return 0.0

    def acierto(self) -> None:
        with self._cerrojo:
            self._intentos = 0
            self._bloqueado_hasta = 0.0
