# Puerta del paquete risk (nuestra): reexporta `risk.py` y `policy.py`,
# cortados ambos de openhands-sdk. Ver NOTICES.md.

"""Riesgo ordenable y políticas de confirmación.

Dos piezas, y las dos sin efectos secundarios: `SecurityRisk`, que se puede
ordenar (LOW < MEDIUM < HIGH; UNKNOWN no es comparable y preguntar por él es un
error del programa), y las políticas —`AlwaysConfirm`, `NeverConfirm`,
`ConfirmRisky` con umbral—, que devuelven un `bool` y no ejecutan nada. Es la
respuesta a «¿pregunto antes de tocar?», y se consulta desde el bucle, no desde
la terminal.

El color no viene: el componente usaba `rich` para pintar el nivel y la capa de
dominio no pinta. La talla está en `scripts/tool` (module C6).
"""

from multiagentg.domain.risk.policy import (
    AlwaysConfirm,
    ConfirmationPolicyBase,
    ConfirmRisky,
    NeverConfirm,
)
from multiagentg.domain.risk.risk import SecurityRisk

__all__ = [
    "AlwaysConfirm",
    "ConfirmRisky",
    "ConfirmationPolicyBase",
    "NeverConfirm",
    "SecurityRisk",
]
