# Puerta del paquete loops (nuestra): reexporta `stuck.py` y `thresholds.py`
# (openhands-sdk, MIT) y el vocabulario propio de `events.py`. Ver NOTICES.md.

"""Detectar bucles: mismo comando, mismo error — y cortarlos a tiempo.

El agente se atasca de formas conocidas: repite la misma acción y recibe la
misma observación; repite la misma acción y recibe el mismo error; se habla a sí
mismo sin que el usuario intervenga; o alterna dos acciones sin avanzar.
`StuckDetector` mira una ventana acotada del historial (20 eventos, después del
último mensaje del usuario) y contesta `is_stuck()`. Antes de cortar, con la
racha de errores justo en el umbral, ofrece **una** advertencia
(`get_action_error_nudge`) para que el modelo corrija la llamada.

Es política de sesión, no dominio ni infraestructura: no ejecuta nada y no sabe
de dónde salen los eventos —los recibe por el puerto `EventLog`—. La talla está
en `scripts/tool` (module C8).
"""

from multiagentg.application.loops.events import (
    ActionEvent,
    AgentErrorEvent,
    CondensationSummaryEvent,
    Event,
    EventLog,
    MessageEvent,
    ObservationBaseEvent,
    ObservationEvent,
)
from multiagentg.application.loops.stuck import (
    MAX_EVENTS_TO_SCAN_FOR_STUCK_DETECTION,
    StuckDetector,
)
from multiagentg.application.loops.thresholds import StuckDetectionThresholds

__all__ = [
    "MAX_EVENTS_TO_SCAN_FOR_STUCK_DETECTION",
    "ActionEvent",
    "AgentErrorEvent",
    "CondensationSummaryEvent",
    "Event",
    "EventLog",
    "MessageEvent",
    "ObservationBaseEvent",
    "ObservationEvent",
    "StuckDetectionThresholds",
    "StuckDetector",
]
