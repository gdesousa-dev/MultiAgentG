# Vocabulario del paquete loops (nuestro): los eventos que compara `stuck.py`
# (cortado de openhands-sdk) y el puerto `EventLog`. Ver NOTICES.md.

"""Los eventos que el detector de bucles sabe comparar, y de dónde los lee.

Nuestro, no es copia. El componente razona sobre sus eventos pydantic
(`openhands/sdk/event/`) y sobre un `ConversationState` entero; el detector solo
necesita saber de cada evento quién lo emite, qué herramienta, con qué
argumentos y qué devolvió. Eso es lo que hay aquí, como `dataclass` congelados y
solo con nombre (`kw_only`): el detector lee, no escribe, y la igualdad que le
importa la define él (`_event_eq`), no el `id`.

`EventLog` es el puerto: quien tenga el historial —la sesión, el store del slice
1, una lista en un test— le da al detector la ventana que pide (`limit`), y nada
más. Es estructural (`Protocol`): no hay que heredar de nada para cumplirlo.
"""

import uuid
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


def _new_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True, kw_only=True)
class Event:
    """Lo que tienen todos: un id propio y quién lo emitió."""

    id: str = field(default_factory=_new_id)
    source: str = "environment"


@dataclass(frozen=True, kw_only=True)
class ActionEvent(Event):
    """El agente llama a una herramienta."""

    source: str = "agent"
    tool_name: str
    action: object = None
    thought: str = ""


@dataclass(frozen=True, kw_only=True)
class ObservationBaseEvent(Event):
    """Lo que vuelve de una herramienta, sea resultado o error."""

    source: str = "environment"
    tool_name: str


@dataclass(frozen=True, kw_only=True)
class ObservationEvent(ObservationBaseEvent):
    """Resultado de la herramienta."""

    observation: object = None
    action_id: str = ""


@dataclass(frozen=True, kw_only=True)
class AgentErrorEvent(ObservationBaseEvent):
    """La herramienta no pudo: el error, tal cual se le contó al modelo."""

    source: str = "agent"
    error: str
    action_id: str = ""


@dataclass(frozen=True, kw_only=True)
class MessageEvent(Event):
    """Un mensaje de texto, del usuario o del agente."""

    source: str
    llm_message: object = None


@dataclass(frozen=True, kw_only=True)
class CondensationSummaryEvent(Event):
    """Un resumen que sustituye historial: no rompe un monólogo."""

    source: str = "environment"
    summary: str = ""


@runtime_checkable
class EventLog(Protocol):
    """El puerto: la ventana de eventos más reciente, de más antiguo a más nuevo."""

    def active_branch(self, limit: int) -> list[Event]: ...


__all__ = [
    "ActionEvent",
    "AgentErrorEvent",
    "CondensationSummaryEvent",
    "Event",
    "EventLog",
    "MessageEvent",
    "ObservationBaseEvent",
    "ObservationEvent",
]
