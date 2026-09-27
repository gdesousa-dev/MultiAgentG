"""Bóveda local de secretos (maestra + cifrado en reposo)."""

from multiagentg.infrastructure.boveda.boveda import (
    BovedaError,
    borrar,
    crear_maestra,
    desbloquear,
    existe,
    guardar,
    leer,
    nombres,
    rotar_clave,
)

__all__ = [
    "BovedaError",
    "borrar",
    "crear_maestra",
    "desbloquear",
    "existe",
    "guardar",
    "leer",
    "nombres",
    "rotar_clave",
]
