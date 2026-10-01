"""Puerto para ejecutar el código Python que escribe el modelo (application).

`application` no abre procesos (R4), así que las tareas del bench que exigen que
el código FUNCIONE, no solo que tenga la forma pedida, piden un `EjecutorPython`.
Su adaptador vive en `infrastructure/ejecutor_python.py` y es quien aísla el
código del modelo (intérprete aparte, plazo, entorno vacío, directorio temporal,
sin red). Junto a quien lo consume, como el resto de puertos del repositorio.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ResultadoEjecucion:
    """Lo que pasó al ejecutar un programa: cómo terminó y qué escribió."""

    #: Código de salida; `None` si hubo que cortarlo (plazo o exceso de salida).
    codigo: int | None
    #: Lo que escribió en la salida estándar (con tope, sin romper por bytes raros).
    salida: str = ""
    #: Lo que escribió en la salida de errores (con tope).
    errores: str = ""
    #: Se pasó del plazo y se cortó (un bucle infinito, por ejemplo).
    agotado: bool = False
    #: Escribió más que el tope de salida y se cortó.
    truncado: bool = False

    @property
    def correcto(self) -> bool:
        """Terminó sola y con código 0."""
        return self.codigo == 0 and not self.agotado and not self.truncado


class EjecutorPython(Protocol):
    def ejecutar(self, programa: str, plazo_s: float) -> ResultadoEjecucion:
        """Ejecuta `programa` (código Python) y lo corta a los `plazo_s` segundos."""
        ...
