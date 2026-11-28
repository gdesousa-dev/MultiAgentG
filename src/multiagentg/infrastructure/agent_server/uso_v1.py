"""La contabilidad y el tope de las llamadas que pasan por `/v1` (P-053, P-115).

Capa: infrastructure (vive con las rutas propias del servidor de agentes).

Decisión del owner: «Todas las llamadas del agente deben pasar por /v1,
centralizando encaminamiento, failover, contabilidad y limites
presupuestarios». Centralizar la contabilidad significa que `/v1` cuenta lo que
sale de cada perfil, y que el tope se aplica ahí, una sola vez, para todos los
clientes (el agente, la CLI, el instalador, el bench).

Qué se cuenta y qué se puede topar, con lo que el repo sabe medir hoy:

- se cuenta la **llamada contestada**, por perfil. Un intento que falló y volcó
  a otro cerebro no se cuenta: ningún cerebro llegó a contestar por él;
- se cuentan **los tokens que el proveedor dijo**, campo a campo (P-115). Lo
  que el proveedor no dijo se queda ausente: ni `total_tokens` se suma de los
  otro dos ni un cero se escribe donde no hubo nada que contar, porque un
  cero se lee como «el proveedor contó cero» y una suma como una medida;
- el **dinero aparece solo donde hay un precio declarado** (`[profiles.price]`
  o el de un modelo, en `brains.toml`). No hay tabla de precios en el repo y
  ninguna se deduce de un nombre de modelo: un nombre no dice lo que un
  proveedor cobra hoy por él. Sin precio se cuentan tokens y se dice que no hay
  precio, que es lo honesto, en vez de enseñar un número que nadie midió;
- el tope sigue siendo de **llamadas** (`MAG_V1_MAX_LLAMADAS`), no de dinero:
  un tope en dinero llegará cuando un perfil declare su precio, y mientras
  tanto frenar sin que nadie lo haya pedido rompería la CLI y el instalador.

La contabilidad por **conversación** no vive aquí: es la que el servidor
vendido ya acumula en el estado de cada conversación (`stats`) y que la
interfaz ya enseña. Hasta ahora se rellenaba con lo que litellm estimaba de
los mensajes, porque `/v1` no devolvía `usage` (medido: 46.544 tokens para un
"hola"); desde P-115 la puerta devuelve lo que el proveedor contó, y esa
cuenta por conversación tiene por fin sus números. Aquí no se duplica: lo que
esta clase guarda es lo que la puerta vio, por perfil.

El tope se escribe por entorno (`MAG_V1_MAX_LLAMADAS`, llamadas contestadas por
perfil mientras el servidor vive), como los demás topes del repo
(`MAG_AUTOMATIZACIONES_*`). Sin la variable no hay tope. Como
`LimiteFrecuencia`, la cuenta vive en memoria: reiniciar el servidor la
reinicia, y eso se dice en vez de prometer una persistencia que no existe.
"""

import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass

from fastapi import HTTPException

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.domain.brain import Price

#: Tope de llamadas contestadas por perfil, mientras el servidor vive.
CAP_ENV = "MAG_V1_MAX_LLAMADAS"

#: Los campos de `Usage` que se suman, con el nombre con el que se publican.
CAMPOS_DE_TOKENS = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
)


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


def dinero_de(uso: Usage | None, precio: Price | None) -> float | None:
    """El dinero de una llamada, o None si no se puede saber.

    Hacen falta las dos cosas: un precio declarado (si no, no hay dinero que
    calcular) y los tokens de entrada y de salida (si el proveedor no los contó,
    cualquier cifra sería inventada). Los tokens de caché ya van dentro de los
    de entrada, así que no se cobran aparte: sumarlos sería cobrarlos dos
    veces.
    """
    if uso is None or precio is None:
        return None
    if uso.prompt_tokens is None or uso.completion_tokens is None:
        return None
    entrada = uso.prompt_tokens * precio.input_per_million / 1_000_000
    salida = uso.completion_tokens * precio.output_per_million / 1_000_000
    return round(entrada + salida, 6)


#: Cuántas llamadas se guardan enteras para poder enseñarlas una a una. La
#: cuenta y los totales no dependen de esta lista: son acumulados, así que un
#: servidor que lleva semanas vivo no guarda más que las últimas.
REGISTRO_MAXIMO = 500


class _Acumulado:
    """Lo que se va sumando de un perfil (o de todos) mientras se cuenta.

    Los campos de tokens se suman solo cuando alguien los contó: un campo que
    nadie contó no aparece en el acumulado, y sumar un cero donde no hubo nada
    sería inventárselo.
    """

    def __init__(self) -> None:
        self.llamadas = 0
        self.tokens: dict[str, int] = {}
        self.dinero = 0.0
        self.con_precio = 0

    def sumar(self, uso: Usage | None, dinero: float | None) -> None:
        self.llamadas += 1
        if uso is not None:
            for campo in CAMPOS_DE_TOKENS:
                valor = getattr(uso, campo)
                if valor is not None:
                    self.tokens[campo] = self.tokens.get(campo, 0) + valor
        if dinero is not None:
            self.dinero += dinero
            self.con_precio += 1

    def payload(self, ultimo_modelo: str = "") -> dict[str, object]:
        """El acumulado como se lee. Sin modelo cuando es el de todos."""
        carga: dict[str, object] = {
            "llamadas": self.llamadas,
            "tokens": dict(self.tokens),
            # El dinero es None mientras ninguna llamada tenga precio: una
            # suma parcial se dice con `llamadas_con_precio`, no con un cero.
            "dinero": round(self.dinero, 6) if self.con_precio else None,
            "llamadas_con_precio": self.con_precio,
        }
        if ultimo_modelo:
            carga["ultimo_modelo"] = ultimo_modelo
        return carga


@dataclass(frozen=True, slots=True)
class Llamada:
    """Una llamada contestada, tal y como la contabilidad la guarda."""

    perfil: str
    modelo: str
    uso: Usage | None
    dinero: float | None

    def payload(self) -> dict[str, object]:
        """La llamada como la lee quien pregunte por la contabilidad."""
        return {
            "perfil": self.perfil,
            "modelo": self.modelo,
            "tokens": self.uso.payload() if self.uso is not None else {},
            "dinero": self.dinero,
        }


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
        self._acumulado: dict[str, _Acumulado] = {}
        self._todos = _Acumulado()
        self._registro: list[Llamada] = []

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

    def contar(
        self,
        perfil: str,
        modelo: str,
        uso: Usage | None = None,
        precio: Price | None = None,
    ) -> None:
        """Una llamada contestada por `perfil`, con su modelo y su uso.

        `uso` es lo que el proveedor dijo (None si no dijo nada) y `precio` el
        que el perfil declara (None si no declara ninguno): el dinero sale de
        los dos, y sin uno de los dos no hay dinero que guardar.
        """
        with self._cerrojo:
            self._llamadas[perfil] = self._llamadas.get(perfil, 0) + 1
            self._modelos[perfil] = modelo
            dinero = dinero_de(uso, precio)
            self._acumulado.setdefault(perfil, _Acumulado()).sumar(uso, dinero)
            self._todos.sumar(uso, dinero)
            self._registro.append(Llamada(perfil, modelo, uso, dinero))
            if len(self._registro) > REGISTRO_MAXIMO:
                del self._registro[: len(self._registro) - REGISTRO_MAXIMO]

    def contar_consulta(
        self, perfil: str, modelo: str, dinero: float | None = None
    ) -> None:
        """Una consulta contestada por `perfil`, con su precio por consulta.

        Un proveedor de búsqueda cobra por consulta, no por token: no hay `Usage`
        que sumar ni precio por millón que aplicar, así que el dinero es el que
        la política declaró para UNA consulta (`None` si no declaró ninguno, y
        entonces la consulta se cuenta sin dinero, igual que un perfil sin precio
        declarado cuenta sus tokens y lo dice). La contabilidad es la misma de
        siempre —el mismo acumulado, el mismo registro, la misma lectura de
        `/api/uso/v1`—: esto no es una segunda cuenta, es una llamada más en la
        única que hay (B-41).
        """
        with self._cerrojo:
            self._llamadas[perfil] = self._llamadas.get(perfil, 0) + 1
            self._modelos[perfil] = modelo
            self._acumulado.setdefault(perfil, _Acumulado()).sumar(None, dinero)
            self._todos.sumar(None, dinero)
            self._registro.append(Llamada(perfil, modelo, None, dinero))
            if len(self._registro) > REGISTRO_MAXIMO:
                del self._registro[: len(self._registro) - REGISTRO_MAXIMO]

    def resumen(self) -> dict[str, dict[str, object]]:
        """Lo que se ha gastado, por perfil, para quien lo quiera leer."""
        with self._cerrojo:
            return {
                perfil: self._resumen_de(perfil) for perfil in sorted(self._llamadas)
            }

    def _resumen_de(self, perfil: str) -> dict[str, object]:
        """El resumen de un perfil. Se llama con el cerrojo puesto."""
        return self._acumulado[perfil].payload(self._modelos.get(perfil, ""))

    def llamadas(self) -> list[dict[str, object]]:
        """Las ultimas llamadas contestadas, con sus tokens y su dinero.

        La lista guarda `REGISTRO_MAXIMO` entradas: los totales no salen de
        aqui, salen de los acumulados, asi que una lista recortada no cambia
        ninguna suma.
        """
        with self._cerrojo:
            return [llamada.payload() for llamada in self._registro]

    def totales(self) -> dict[str, object]:
        """La suma de todos los perfiles, con la misma forma que cada uno."""
        with self._cerrojo:
            return self._todos.payload()
