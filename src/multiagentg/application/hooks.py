"""Los hooks de `hooks.toml`: qué significa cada modo en cada punto del turno (P-043).

Los cuatro puntos del turno son `pre_tool`, `post_tool`, `pre_message` y
`post_message`, y cada uno se guarda con un modo: `allow`, `deny` o `ask`. Hasta
aquí solo `pre_tool` y el `deny` de `pre_message` se interpretaban; los otros se
guardaban y se mostraban en la interfaz sin que nada los leyera. Esta es la
lectura, pura, para que los cuatro puntos y los tres modos tengan un sentido
comprobado y un único sitio donde se diga.

La regla que los ordena es *cuándo* corre el hook:

- un hook **anterior** (`pre_tool`, `pre_message`) corta antes de que pase nada,
  así que `ask` se puede preguntar: se confirma y, aprobada, la operación sigue;
- un hook **posterior** (`post_tool`, `post_message`) corre cuando la acción YA
  ocurrió, así que preguntar no la deshace: `ask` y `deny` frenan con su motivo
  y ninguno de los dos autoriza nada. Lo irrevocable se autoriza en el anterior
  (`pre_tool`), que es donde todavía se puede decir que no.

La huella de una operación (`huella_de_operacion`) es lo que ata una aprobación a
lo que se aprobó: cambian los argumentos, el contexto o el punto del turno, y la
aprobación vigente deja de valer.
"""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

#: Los cuatro puntos del turno, en el orden en que se leen.
HOOKS = ("pre_tool", "post_tool", "pre_message", "post_message")
#: Los que corren cuando la acción ya ocurrió.
HOOKS_POSTERIORES = ("post_tool", "post_message")
#: Los que cortan antes de que ocurra.
HOOKS_ANTERIORES = ("pre_tool", "pre_message")
#: Los modos que acepta `/api/hooks/<nombre>` y `hooks.toml`.
MODOS = ("allow", "deny", "ask")


class Efecto(StrEnum):
    """Lo que un hook en un modo produce, sin hablar de HTTP ni de ficheros."""

    PERMITIR = "permitir"
    CONFIRMAR = "confirmar"
    DETENER = "detener"


@dataclass(frozen=True, slots=True)
class Sentido:
    """El efecto de un hook en un modo, y el motivo que se le da a quien para."""

    efecto: Efecto
    motivo: str


def sentido_de_hook(hook: str, modo: str) -> Sentido:
    """Qué hace `hook` en `modo`, y por qué.

    Un modo que no es `allow`/`deny`/`ask` se lee del lado que frena: en un hook
    anterior se pregunta (como `ask`, que es lo más conservador que todavía deja
    seguir) y en uno posterior se detiene. Con un `hooks.toml` que no se puede
    leer, `gate_ejecucion.leer_contexto` va más lejos y lo deniega todo.
    """
    if hook in HOOKS_POSTERIORES:
        if modo == "allow":
            return Sentido(Efecto.PERMITIR, f"el hook {hook} está en allow")
        if modo == "deny":
            return Sentido(
                Efecto.DETENER,
                f"el hook {hook} está en deny: corre cuando la acción ya "
                "ocurrió, así que no se puede deshacer; se detiene y se dice "
                "por qué",
            )
        return Sentido(
            Efecto.DETENER,
            f"el hook {hook} está en {modo}: corre cuando la acción ya ocurrió, "
            "así que preguntar no la deshace; se detiene en vez de preguntar "
            "(lo irrevocable se autoriza en pre_tool)",
        )
    if modo == "deny":
        return Sentido(
            Efecto.DETENER, f"el hook {hook} está en deny: nada pasa por aquí"
        )
    if modo == "ask":
        return Sentido(
            Efecto.CONFIRMAR,
            f"el hook {hook} está en ask: hace falta confirmarlo antes",
        )
    if modo == "allow":
        return Sentido(Efecto.PERMITIR, f"el hook {hook} está en allow")
    return Sentido(
        Efecto.CONFIRMAR,
        f"el hook {hook} tiene un modo que no existe ({modo}): se pide confirmar",
    )


def huella_de_operacion(
    herramienta: str, argumentos: object, contexto: object = None
) -> str:
    """El hash estable de `(herramienta, argumentos, contexto)`.

    Es lo que hace que una aprobación valga para una operación y ninguna otra:
    el mismo argumento escrito con las claves en otro orden da la misma huella,
    y cualquier cambio —el texto de un mensaje, el modelo, el punto del turno—
    da otra. No lleva datos que no hagan falta: es un hash, no el argumento.
    """
    carga = json.dumps(
        [herramienta, argumentos, contexto],
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(carga.encode("utf-8")).hexdigest()[:32]


#: Una aprobación recordada en el almacén: la huella que la ata a la operación,
#: su operación, su origen, su contexto y la caducidad en epoch del reloj de
#: pared. Se declara con sus tipos porque un `dict` es invariable en el valor:
#: un `object` suelto no valdría para leerla.
Recordada = dict[str, float | str]


class MemoriaDeAprobaciones(Protocol):
    """Las aprobaciones recordadas, donde los permisos ya viven (P-119).

    `application` no guarda nada que sobreviva al proceso: la implementación lee
    y escribe `permisos.toml` (`infrastructure.agent_server.mag_api`). Lo
    recordado no amplía el alcance de lo que se aprobó —se consulta por la
    huella exacta de la operación— y no es silencioso: caduca, se ve en la misma
    pantalla que la bandeja y se puede olvidar.
    """

    def recordadas(self) -> list[Recordada]: ...

    def recordar(self, entrada: Recordada) -> Recordada: ...

    def olvidar(self, huella: str) -> bool: ...


class Aprobaciones(Protocol):
    """Las confirmaciones pendientes y aprobadas, tal como las gasta una puerta.

    Vive en `infrastructure.agent_server.gate_ejecucion` (memoria, reloj y
    caducidad); aquí solo se pide el puerto, porque `application` no guarda nada
    que sobreviva al proceso. Lo que la ejecución anterior dejó pendiente sí
    sobrevive, desde P-118, pero lo guarda la infraestructura: la sesión lo
    espeja para que la bandeja vuelva a enseñarlo. La implementación es la misma
    que usa la ruta bash: una aprobación por operación, de un solo uso y con
    caducidad.

    Desde P-119 una aprobación puede además recordarse: `aprobar` con
    `recordar=True` la guarda donde los permisos ya viven, atada a la huella de
    la operación, y `consumir_operacion` la reconoce sin gastarla —recordar no
    convierte la aprobación en permanente ni en silenciosa: caduca, se ve en la
    misma pantalla que la bandeja y se puede olvidar.
    """

    def pedir_operacion(self, operacion: str) -> str: ...

    def aprobar(self, clave: str, recordar: bool = False) -> bool: ...

    def consumir_operacion(self, operacion: str) -> bool: ...
