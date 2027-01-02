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
- el tope seguía siendo de **llamadas** (`MAG_V1_MAX_LLAMADAS`), no de dinero:
  frenar sin que nadie lo hubiera pedido rompía la CLI y el instalador. Desde
  que un perfil puede declarar su precio (P-115, B-01) hay dinero que topar, y
  el tope de dinero existe (B-34, el párrafo que sigue).

Desde B-34 hay también **topes mensuales de dinero** por nivel (workspace,
usuario y agente), declarados en `prefs.toml` (`[presupuesto]`, con la capa
`.mag/` de un proyecto encima). El dinero que topan es EL MISMO de esta
contabilidad —el que `dinero_de` calcula con el precio declarado—: los topes
son cubetas sobre esta única suma, no una segunda cuenta, y la comprobación
vive aquí (`exigir_presupuesto`) porque la cuenta y el tope se deciden juntos,
bajo el mismo cerrojo. Lo que no tiene precio declarado no suma dinero a ningún
nivel (no hay número que sumar), y el mes es UTC: el día 1 a las 00:00 UTC las
cubetas empiezan en cero.

Desde B-36 cada llamada guardada lleva además el **instante** en que se
contestó (UTC) y las **identidades** a las que su dinero se atribuye
(espacio, usuario y agente de B-34): son las dos cosas que el informe de uso
por día y por persona necesita, y ya existían en esta clase —`contar` recibe
`ahora` y `ambitos` desde que el presupuesto mensual se decidió aquí—, así que
no se añade ningún campo nuevo a la ruta ni una segunda contabilidad: se
guardan en la lista de llamadas, que ya es de donde se lee cada una. Siguen
siendo los datos que la política de privacidad ya decidió guardar: ni la
consulta ni su respuesta, ni una dirección, ni un proveedor que no estuviera
ya en el perfil. Lo que esas identidades no son: un nombre de persona real
—el servidor escucha en loopback con un único token, así que hay un usuario
por máquina y su identidad es `user`—, y el "agente" es el declarado en
`prefs.toml`, no una cuenta de nadie.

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
`LimiteFrecuencia`, el tope y las cubetas del presupuesto son de este proceso:
reiniciar el servidor los reinicia. El HISTORIAL, en cambio, se guarda cuando
`UsoV1` recibe una ruta (fila 99 de la paridad): cada llamada se añade a un
sqlite junto al estado y una instancia nueva reconstruye sus totales y sus
últimas llamadas de él. Lo que no se restaura son las cubetas: un presupuesto
ha sido siempre un freno de proceso en marcha, y el historial no promete
otra cosa que contar lo que ya pasó.
"""

import contextlib
import json
import logging
import os
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.domain.brain import Price
from multiagentg.domain.budget import (
    LEVELS,
    Budget,
    Scope,
    month_key,
    seconds_until_reset,
)
from multiagentg.infrastructure.agent_server.limite_frecuencia import cupo_agotado

logger = logging.getLogger(__name__)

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


def _ahora_utc() -> datetime:
    """El instante actual, en UTC, para el mes del presupuesto (B-34)."""
    return datetime.now(UTC)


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
    """Una llamada contestada, tal y como la contabilidad la guarda.

    Desde B-36 lleva el instante de la respuesta (`momento`, UTC) y las
    identidades a las que su dinero se atribuye (`ambitos`, B-34): con ellas el
    registro se puede agrupar por día y por persona, que es lo que el informe
    de uso necesita, sin que la contabilidad sume nada nuevo —los acumulados
    siguen siendo los de siempre y esta lista no cambia ninguna suma—.

    `ambitos` es None cuando quien contó no atribuyó el dinero a ningún nivel
    (un calentamiento, una consulta de búsqueda): la llamada se cuenta igual,
    pero no se le inventa una identidad que nadie declaró.
    """

    perfil: str
    modelo: str
    uso: Usage | None
    dinero: float | None
    momento: datetime
    ambitos: Scope | None = None

    def payload(self) -> dict[str, object]:
        """La llamada como la lee quien pregunte por la contabilidad."""
        return {
            "perfil": self.perfil,
            "modelo": self.modelo,
            "tokens": self.uso.payload() if self.uso is not None else {},
            "dinero": self.dinero,
            "momento": self.momento.isoformat(),
            "persona": self.ambitos.user if self.ambitos is not None else "",
            "agente": self.ambitos.agent if self.ambitos is not None else "",
        }


class UsoV1:
    """Lo que cada perfil ha contestado, y el tope que lo frena.

    Un único cerrojo: `/v1` atiende las peticiones en hilos distintos y la
    cuenta y el tope se deciden juntos, o dos llamadas simultáneas pasarían del
    tope las dos.
    """

    def __init__(self, maximo: int | None = None, ruta: Path | None = None) -> None:
        if maximo is not None and maximo < 1:
            raise TopeInvalido(f"tope fuera de rango: {maximo!r}")
        self.maximo = maximo
        self._ruta = Path(ruta) if ruta is not None else None
        self._cerrojo = threading.Lock()
        self._llamadas: dict[str, int] = {}
        self._modelos: dict[str, str] = {}
        self._acumulado: dict[str, _Acumulado] = {}
        self._todos = _Acumulado()
        self._registro: list[Llamada] = []
        # El presupuesto mensual por nivel (B-34): el MISMO dinero de esta
        # contabilidad, en cubetas de un mes UTC. Las claves son
        # (nivel, identidad) y solo existen mientras el mes vive: el día 1 UTC
        # se vacían y el gasto del mes anterior no se arrastra. Sin topes
        # declarados nadie mira estas cubetas y nada se frena.
        self._mes = ""
        self._gasto: dict[tuple[str, str], float] = {}
        if self._ruta is not None:
            self._cargar()

    # -- Persistencia del historial (fila 99) ---------------------------------
    # Un sqlite aparte (`uso.db` junto al estado): el `mag.db` del almacén de
    # conversaciones tiene su contrato cerrado de tablas, y esta contabilidad
    # no es suya. Solo se guarda lo que la lista de llamadas ya guarda: ni la
    # consulta ni su respuesta, ni una clave. Las cubetas del presupuesto NO
    # se restauran (ver el docstring del módulo).

    def _conectar(self) -> sqlite3.Connection:
        assert self._ruta is not None
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        conexion = sqlite3.connect(self._ruta)
        try:
            conexion.execute(
                "CREATE TABLE IF NOT EXISTS llamadas ("
                "perfil TEXT, modelo TEXT, uso TEXT, dinero REAL, "
                "momento TEXT, ambitos TEXT)"
            )
        except BaseException:
            # Closed before propagating: an open handle would keep a corrupt
            # file locked on Windows and stop it being replaced.
            conexion.close()
            raise
        return conexion

    def _cargar(self) -> None:
        assert self._ruta is not None
        conexion = None
        try:
            conexion = self._conectar()
            filas = conexion.execute(
                "SELECT perfil, modelo, uso, dinero, momento, ambitos "
                "FROM llamadas ORDER BY rowid"
            ).fetchall()
        except sqlite3.Error as exc:
            # Un fichero que no es sqlite (o ilegible) no tumba el servidor:
            # se empieza de cero, y el fichero se rehace en la primera subida.
            logger.warning(
                "el historial de uso %s no se pudo leer (%s)", self._ruta, exc
            )
            if conexion is not None:
                conexion.close()
                conexion = None
            with contextlib.suppress(OSError):
                self._ruta.unlink()
            return
        finally:
            if conexion is not None:
                conexion.close()
        for perfil, modelo, uso_json, dinero, momento_iso, ambitos_json in filas:
            uso = None
            if uso_json:
                datos = json.loads(uso_json)
                uso = Usage(
                    prompt_tokens=datos.get("prompt_tokens"),
                    completion_tokens=datos.get("completion_tokens"),
                    total_tokens=datos.get("total_tokens"),
                    cache_read_tokens=datos.get("cache_read_tokens"),
                    cache_write_tokens=datos.get("cache_write_tokens"),
                    reasoning_tokens=datos.get("reasoning_tokens"),
                )
            ambitos = Scope(**json.loads(ambitos_json)) if ambitos_json else None
            momento = datetime.fromisoformat(momento_iso)
            self._llamadas[perfil] = self._llamadas.get(perfil, 0) + 1
            self._modelos[perfil] = modelo
            self._acumulado.setdefault(perfil, _Acumulado()).sumar(uso, dinero)
            self._todos.sumar(uso, dinero)
            self._registro.append(
                Llamada(perfil, modelo, uso, dinero, momento, ambitos)
            )
        if len(self._registro) > REGISTRO_MAXIMO:
            del self._registro[: len(self._registro) - REGISTRO_MAXIMO]

    def _guardar(self, llamada: Llamada) -> None:
        """Se llama con el cerrojo puesto: una fila más en el historial."""
        if self._ruta is None:
            return
        conexion = None
        try:
            conexion = self._conectar()
            conexion.execute(
                "INSERT INTO llamadas VALUES (?, ?, ?, ?, ?, ?)",
                (
                    llamada.perfil,
                    llamada.modelo,
                    json.dumps(llamada.uso.payload(), sort_keys=True)
                    if llamada.uso is not None
                    else None,
                    llamada.dinero,
                    llamada.momento.isoformat(),
                    json.dumps(
                        {
                            "workspace": llamada.ambitos.workspace,
                            "user": llamada.ambitos.user,
                            "agent": llamada.ambitos.agent,
                            "held_agent": llamada.ambitos.held_agent,
                        },
                        sort_keys=True,
                    )
                    if llamada.ambitos is not None
                    else None,
                ),
            )
            conexion.commit()
        except (sqlite3.Error, OSError) as exc:
            logger.warning(
                "la llamada de %s no se pudo guardar en el historial (%s)",
                llamada.perfil,
                exc,
            )
        finally:
            if conexion is not None:
                conexion.close()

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

    def exigir_presupuesto(
        self,
        ambitos: Scope,
        politico: Budget,
        ahora: datetime,
    ) -> None:
        """Deja pasar, o lanza el 429 del presupuesto mensual agotado (B-34).

        Se comprueba antes de llamar a ningún cerebro, igual que el tope de
        llamadas: un presupuesto existe para que una conversación que se pasó
        deje de gastar, no para cobrarle el aviso después. Cada nivel con tope
        declarado se mira con SU identidad, y el primero agotado corta.

        El 429 es el de `limite_frecuencia.cupo_agotado` —el mismo que el
        limitador de frecuencia y la bóveda— con el `Retry-After` que le queda
        al mes: los segundos hasta el día 1 a las 00:00 UTC. Un tope en `0`
        corta desde la primera llamada: cero gastado ya está en cero, que es lo
        que significa haber declarado un tope de cero dólares.
        """
        with self._cerrojo:
            self._abrir_mes_si_toca(ahora)
            for nivel, tope in politico.declared():
                for identidad in ambitos.identities(nivel):
                    gasto = self._gasto.get((nivel, identidad), 0.0)
                    if gasto >= tope:
                        raise cupo_agotado(
                            seconds_until_reset(ahora),
                            "el presupuesto mensual de "
                            f"{nivel} {identidad!r} está agotado "
                            f"({round(gasto, 6)} de {tope} USD); "
                            "se reinicia el 1 de mes a las 00:00 UTC; "
                            "no se llamó a ningún cerebro",
                        )

    def _abrir_mes_si_toca(self, ahora: datetime) -> None:
        """El mes en vigor, y las cubetas vacías si el mes cambió.

        Se llama con el cerrojo puesto. El mes es UTC: el día 1 a las 00:00 UTC
        las cubetas empiezan en cero, que es el reinicio que el presupuesto
        promete, y el gasto del mes anterior no se arrastra.
        """
        mes = month_key(ahora)
        if mes != self._mes:
            self._mes = mes
            self._gasto.clear()

    def _sumar_al_presupuesto(
        self,
        ambitos: Scope | None,
        dinero: float | None,
        ahora: datetime,
    ) -> None:
        """El dinero de una llamada, en las cubetas de sus niveles (B-34).

        Se llama con el cerrojo puesto. Sin ámbitos o sin dinero no hay nada que
        atribuir: una llamada sin precio declarado no suma a ningún nivel,
        porque no hay número que sumar —se cuenta, pero no gasta.
        """
        if ambitos is None or dinero is None:
            return
        for nivel in LEVELS:
            for identidad in ambitos.identities(nivel):
                clave = (nivel, identidad)
                self._gasto[clave] = self._gasto.get(clave, 0.0) + dinero

    def contar(
        self,
        perfil: str,
        modelo: str,
        uso: Usage | None = None,
        precio: Price | None = None,
        ambitos: Scope | None = None,
        ahora: datetime | None = None,
    ) -> None:
        """Una llamada contestada por `perfil`, con su modelo y su uso.

        `uso` es lo que el proveedor dijo (None si no dijo nada) y `precio` el
        que el perfil declara (None si no declara ninguno): el dinero sale de
        los dos, y sin uno de los dos no hay dinero que guardar.

        `ambitos` son las identidades a las que el dinero de esta llamada se
        atribuye (workspace, usuario, agente, B-34): con ellas el MISMO dinero
        de esta contabilidad suma a las cubetas del presupuesto mensual. Sin
        ellas la llamada se cuenta como siempre y no gasta presupuesto de nadie,
        que es lo que hacía esta clase antes de que existiera.
        """
        with self._cerrojo:
            self._llamadas[perfil] = self._llamadas.get(perfil, 0) + 1
            self._modelos[perfil] = modelo
            dinero = dinero_de(uso, precio)
            self._acumulado.setdefault(perfil, _Acumulado()).sumar(uso, dinero)
            self._todos.sumar(uso, dinero)
            momento = ahora or _ahora_utc()
            self._abrir_mes_si_toca(momento)
            self._sumar_al_presupuesto(ambitos, dinero, momento)
            llamada = Llamada(perfil, modelo, uso, dinero, momento, ambitos)
            self._registro.append(llamada)
            self._guardar(llamada)
            if len(self._registro) > REGISTRO_MAXIMO:
                del self._registro[: len(self._registro) - REGISTRO_MAXIMO]

    def contar_consulta(
        self,
        perfil: str,
        modelo: str,
        dinero: float | None = None,
        ambitos: Scope | None = None,
        ahora: datetime | None = None,
    ) -> None:
        """Una consulta contestada por `perfil`, con su precio por consulta.

        Un proveedor de búsqueda cobra por consulta, no por token: no hay `Usage`
        que sumar ni precio por millón que aplicar, así que el dinero es el que
        la política declaró para UNA consulta (`None` si no declaró ninguno, y
        entonces la consulta se cuenta sin dinero, igual que un perfil sin precio
        declarado cuenta sus tokens y lo dice). La contabilidad es la misma de
        siempre —el mismo acumulado, el mismo registro, la misma lectura de
        `/api/uso/v1`—: esto no es una segunda cuenta, es una llamada más en la
        única que hay (B-41). Con `ambitos` también suma al presupuesto mensual
        de sus niveles, con ese mismo dinero (B-34).
        """
        with self._cerrojo:
            self._llamadas[perfil] = self._llamadas.get(perfil, 0) + 1
            self._modelos[perfil] = modelo
            self._acumulado.setdefault(perfil, _Acumulado()).sumar(None, dinero)
            self._todos.sumar(None, dinero)
            momento = ahora or _ahora_utc()
            self._abrir_mes_si_toca(momento)
            self._sumar_al_presupuesto(ambitos, dinero, momento)
            llamada = Llamada(perfil, modelo, None, dinero, momento, ambitos)
            self._registro.append(llamada)
            self._guardar(llamada)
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
