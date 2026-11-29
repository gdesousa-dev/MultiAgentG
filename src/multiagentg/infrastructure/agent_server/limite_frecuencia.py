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

from multiagentg.domain.websearch import MAX_PER_MINUTE

#: Conexiones a una URL ajena (`/api/brains/connect`) por minuto.
CONNECT_POR_MINUTO = 10
#: Llamadas a la API de búsqueda (`/api/investigar`) por minuto. Es el valor por
#: defecto de la política de búsqueda (B-41): un solo número para las dos, para
#: que la ruta y el modelo de dominio no puedan discrepar.
INVESTIGAR_POR_MINUTO = MAX_PER_MINUTE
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

    @property
    def maximo(self) -> int:
        """El cupo de la ventana, tal y como está ahora."""
        return self._maximo

    def fijar_maximo(self, maximo: int) -> None:
        """Cambia el cupo de la MISMA ventana: las llamadas ya gastadas siguen gastadas.

        Es lo que hace que el límite sea configurable sin perder la cuenta que
        ya se hizo (B-41): bajar el cupo por debajo de lo gastado deja el
        siguiente hueco esperando, que es lo que significa haber bajado el cupo.
        """
        if maximo < 1:
            raise ValueError("hace falta al menos una llamada por ventana")
        with self._cerrojo:
            self._maximo = maximo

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


def cupo_agotado(espera: float, detalle: str) -> HTTPException:
    """El 429 con `Retry-After` de un cupo agotado, el que sea.

    Lo construye UN solo sitio (el 429 del presupuesto mensual, B-34, usa este
    mismo) para que la cabecera no se calcule de dos maneras: los segundos son
    `ceil(espera)` y viajan en `Retry-After`, igual que en la bóveda.
    """
    segundos = math.ceil(espera)
    return HTTPException(
        status_code=429,
        detail=detalle,
        headers={"Retry-After": str(segundos)},
    )


def exigir_cupo(limite: LimiteFrecuencia) -> None:
    """Deja pasar o lanza un 429 con `Retry-After`, igual que el de la bóveda."""
    espera = limite.reservar()
    if espera > 0:
        raise cupo_agotado(
            espera, f"demasiadas peticiones: reintenta en {math.ceil(espera)} s"
        )


def ajustar_a_la_politica(limite: LimiteFrecuencia, politica) -> LimiteFrecuencia:
    """El MISMO limitador, con el cupo que la política de búsqueda pide (B-41).

    No se crea un limitador nuevo por política: la cuenta de la ventana es del
    limitador que la aplicación ya tiene, y crearla de nuevo sería una segunda
    cuenta para la misma acción. El cupo se ajusta en el sitio; la ventana
    deslizante y lo ya gastado se quedan como estaban, porque un límite es el
    ritmo de salida, no un contador que empiece de cero en cada petición.
    """
    if limite.maximo != politica.max_per_minute:
        limite.fijar_maximo(politica.max_per_minute)
    return limite
