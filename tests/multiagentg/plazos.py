"""Plazos y márgenes de los tests que miden tiempo (P-102).

Una cota absoluta («tarda menos de 2,5 s») se rompe en un equipo cargado. El
runner de CI comparte máquina con otros runners y con compilaciones: en esa
máquina un corte de plazo que tarda 4 s sin carga midió 34,9 s, y arrancar el
intérprete de Python pasó de 20 s. El test falló sin que el código cambiara.

Reglas, comprobadas por `test_cotas_de_tiempo.py` (no hay cotas con número suelto):

1. Lo que el código bajo prueba NO debe esperar (un servidor que no contesta, un
   DNS que no responde) se retiene `RETENCION_S`, y la cota es «volvió antes de que
   acabase la retención»: dista del tiempo real órdenes de magnitud. Si el código
   esperase de más, el test falla por su resultado (la respuesta tardía llega).
2. Un programa que SÍ debe terminar corre con `PLAZO_HOLGADO_S`: ahí el plazo es la
   red de seguridad, no lo que se mide.
3. Si lo que se mide es el plazo mismo (un bucle infinito cortado a 1 s), la cota es
   el plazo más `MARGEN_S`.
4. Si la diferencia es «un plazo» frente a «N plazos», se usa un N grande y la cota
   queda en la mitad: con N = 6 la holgura para el equipo cargado es de cuatro plazos.
"""

from multiagentg.application.bench.ejecutor import ResultadoEjecucion
from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal

#: Cuánto retiene un servidor (o un DNS) falso la respuesta que el código no debe
#: esperar. Es la cota máxima de esas pruebas; los servidores falsos la sueltan al
#: cerrarse, así que no alarga ninguna ejecución que pase.
RETENCION_S = 120.0

#: Plazo de un programa que debe acabar solo: sirve de red de seguridad.
PLAZO_HOLGADO_S = 120.0

#: Plazo de un proceso hijo que debe acabar solo (arrancar Python con los paquetes
#: del producto, o PowerShell, tardó más de dos minutos en el runner cargado).
PLAZO_PROCESO_S = 600.0

#: Lo que puede añadirse a un plazo medido por el cargado del equipo.
MARGEN_S = 60.0


class EjecutorHolgado:
    """El ejecutor de verdad con un suelo en el plazo: `max(plazo, PLAZO_HOLGADO_S)`.

    Las comprobaciones del bench llevan su plazo de producto (10 s) y arrancar el
    intérprete en un equipo cargado puede gastarlo entero: el programa correcto se
    daba por colgado. Los tests que miden que el código SE CORTA por plazo usan
    `EjecutorPythonLocal` tal cual; todos los demás, este.
    """

    def ejecutar(self, programa: str, plazo_s: float) -> ResultadoEjecucion:
        return EjecutorPythonLocal().ejecutar(programa, max(plazo_s, PLAZO_HOLGADO_S))
