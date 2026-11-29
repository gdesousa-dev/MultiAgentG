"""Provider accounts (infrastructure layer, B-09).

The registry of accounts per provider and the operations over it live in
`cuentas`; what an account is is `domain.cuenta`. The credentials live in the
protected store the product already has (ADR 0061), and the command of a
`comando` account runs only when the execution gate says so.
"""

from multiagentg.domain.cuenta import Cuenta, CuentaError, ProveedorDeCuentas
from multiagentg.infrastructure.cerebros.cuentas import (
    CUENTAS_FILENAME,
    SEGUNDOS_DEL_COMANDO,
    activar,
    agregar,
    aplicar_a_entorno,
    borrar,
    cargar,
    credencial_de,
    cuenta_activa,
    env_en_uso,
    renombrar,
)

__all__ = [
    "CUENTAS_FILENAME",
    "SEGUNDOS_DEL_COMANDO",
    "Cuenta",
    "CuentaError",
    "ProveedorDeCuentas",
    "activar",
    "agregar",
    "aplicar_a_entorno",
    "borrar",
    "cargar",
    "credencial_de",
    "cuenta_activa",
    "env_en_uso",
    "renombrar",
]
