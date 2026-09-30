"""Sonda HTTP de cerebros (infrastructure): el adaptador de `SondaCerebro`.

`sonda` hace el GET y `destinos` decide a qué direcciones se sale y si la clave
puede ir en esa petición; las dos protecciones valen para `mag health` y para el
descubrimiento de modelos.
"""

from multiagentg.infrastructure.brain_health.sonda import SondaHttp

__all__ = ["SondaHttp"]
