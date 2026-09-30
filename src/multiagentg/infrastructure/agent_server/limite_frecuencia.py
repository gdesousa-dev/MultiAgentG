"""Límite de frecuencia en memoria para las rutas que salen a la red (P-055).

Capa: infrastructure (vive con el montaje del servidor vendido).

Complementa a `limite_intentos`: aquel frena a quien prueba un secreto (cuenta
fallos y se bloquea cada vez más); este frena el ritmo de una acción que cuesta
algo aunque salga bien (abrir una conexión a una URL ajena, llamar a una API de
pago). Ventana deslizante: como mucho `maximo` llamadas en cualquier intervalo
de `ventana_s` segundos.

Solo cuentan las llamadas que se dejan pasar: lo rechazado no gasta cupo ni
alarga la espera, y las peticiones sin Bearer ni siquiera llegan aquí (se
comprueba la auth antes), así que un cliente sin el token no puede agotar el
cupo de la interfaz.

Solo vive en memoria: reiniciar el servidor lo reinicia. Un único cupo por
aplicación, sin distinguir clientes: el servidor solo escucha en loopback y
autentica con un único token.
"""

import math
import time
from collections import deque
from collections.abc import Callable
from threading import Lock

from fastapi import HTTPException

#: Conexiones a una URL ajena (`/api/brains/connect`) por minuto.
CONNECT_POR_MINUTO = 10
#: Llamadas a la API de búsqueda (`/api/investigar`) por minuto.
INVESTIGAR_POR_MINUTO = 10
VENTANA_S = 60.0


class LimiteFrecuencia:
    def __init__(
        self,
        maximo: int,
        ventana_s: float = VENTANA_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        if maximo < 1 or ventana_s <= 0:
            raise ValueError("hace falta al menos una llamada y una ventana positiva")
        self._maximo = maximo
        self._ventana = ventana_s
        self._reloj = reloj
        self._cerrojo = Lock()
        self._marcas: deque[float] = deque()

    def reservar(self) -> float:
        """0.0 si se puede llamar (y la llamada queda contada); si no, los
        segundos que faltan para que se libere un hueco."""
        with self._cerrojo:
            ahora = self._reloj()
            while self._marcas and self._marcas[0] <= ahora - self._ventana:
                self._marcas.popleft()
            if len(self._marcas) >= self._maximo:
                return self._marcas[0] + self._ventana - ahora
            self._marcas.append(ahora)
            return 0.0


def exigir_cupo(limite: LimiteFrecuencia) -> None:
    """Deja pasar o lanza un 429 con `Retry-After`, igual que el de la bóveda."""
    espera = limite.reservar()
    if espera > 0:
        segundos = math.ceil(espera)
        raise HTTPException(
            status_code=429,
            detail=f"demasiadas peticiones: reintenta en {segundos} s",
            headers={"Retry-After": str(segundos)},
        )
