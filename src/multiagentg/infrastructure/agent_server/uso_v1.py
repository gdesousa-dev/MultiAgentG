"""La contabilidad y el tope de las llamadas que pasan por `/v1` (P-053).

Capa: infrastructure (vive con las rutas propias del servidor de agentes).

Decisión del owner: «Todas las llamadas del agente deben pasar por /v1,
centralizando encaminamiento, failover, contabilidad y limites
presupuestarios». Centralizar la contabilidad significa que `/v1` cuenta lo que
sale de cada perfil, y que el tope se aplica ahí, una sola vez, para todos los
clientes (el agente, la CLI, el instalador, el bench).

Qué se cuenta y qué se puede topar, con lo que el repo sabe medir hoy:

- se cuenta la **llamada contestada**, por perfil. Un intento que falló y volcó
  a otro cerebro no se cuenta: ningún cerebro llegó a contestar por él;
- **no hay dinero que medir**: no existe una tabla de precios por modelo en el
  repo (solo las claves del catálogo de litellm, que `brain_discovery` usa para
  adivinar el proveedor de un nombre) y el transporte no devuelve `usage`
  (`litellm_transport` entrega texto y llamadas a herramienta, nada más). Por
  eso el tope es de llamadas, y por eso se dice aquí en lugar de fingir un
  precio: un tope en dinero llegará cuando haya precios y uso que cobrar.

El tope se escribe por entorno (`MAG_V1_MAX_LLAMADAS`, llamadas contestadas por
perfil mientras el servidor vive), como los demás topes del repo
(`MAG_AUTOMATIZACIONES_*`). Sin la variable no hay tope: frenar sin que nadie lo
haya pedido rompería la CLI y el instalador. Como `LimiteFrecuencia`, la cuenta
vive en memoria: reiniciar el servidor la reinicia, y eso se dice en vez de
prometer una persistencia que no existe.
"""

import os
import threading
from collections.abc import Mapping

from fastapi import HTTPException

#: Tope de llamadas contestadas por perfil, mientras el servidor vive.
CAP_ENV = "MAG_V1_MAX_LLAMADAS"


class TopeInvalido(ValueError):
    """El tope escrito en el entorno no es un número de llamadas."""


def tope_del_entorno(entorno: Mapping[str, str] | None = None) -> int | None:
    """El tope por perfil, o None si no hay ninguno escrito."""
    entorno = os.environ if entorno is None else entorno
    crudo = entorno.get(CAP_ENV)
    if crudo is None or not crudo.strip():
        return None
    try:
        valor = int(crudo.strip())
    except ValueError as e:
        raise TopeInvalido(
            f"{CAP_ENV}={crudo!r} no es un número entero de llamadas"
        ) from e
    if valor < 1:
        raise TopeInvalido(f"{CAP_ENV}={valor} fuera de rango (al menos una llamada)")
    return valor


class UsoV1:
    """Lo que cada perfil ha contestado, y el tope que lo frena.

    Un único cerrojo: `/v1` atiende las peticiones en hilos distintos y la
    cuenta y el tope se deciden juntos, o dos llamadas simultáneas pasarían del
    tope las dos.
    """

    def __init__(self, maximo: int | None = None) -> None:
        if maximo is not None and maximo < 1:
            raise TopeInvalido(f"tope fuera de rango: {maximo!r}")
        self.maximo = maximo
        self._cerrojo = threading.Lock()
        self._llamadas: dict[str, int] = {}
        self._modelos: dict[str, str] = {}

    def exigir_cupo(self, perfil: str) -> None:
        """Deja pasar o lanza un 429 que nombra al perfil y su tope.

        Se comprueba antes de llamar a ningún cerebro: el tope existe para que
        una conversación que se pasó de presupuesto deje de gastar, no para
        cobrarle el aviso después.
        """
        if self.maximo is None:
            return
        with self._cerrojo:
            hechas = self._llamadas.get(perfil, 0)
            if hechas >= self.maximo:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"el perfil {perfil!r} llegó a su tope de "
                        f"{self.maximo} llamadas ({CAP_ENV}); "
                        "no se llamó a ningún cerebro"
                    ),
                )

    def contar(self, perfil: str, modelo: str) -> None:
        """Una llamada contestada por `perfil`, con su modelo."""
        with self._cerrojo:
            self._llamadas[perfil] = self._llamadas.get(perfil, 0) + 1
            self._modelos[perfil] = modelo

    def resumen(self) -> dict[str, dict[str, object]]:
        """Lo que se ha gastado, por perfil, para quien lo quiera leer."""
        with self._cerrojo:
            return {
                perfil: {
                    "llamadas": hechas,
                    "ultimo_modelo": self._modelos.get(perfil, ""),
                }
                for perfil, hechas in sorted(self._llamadas.items())
            }
