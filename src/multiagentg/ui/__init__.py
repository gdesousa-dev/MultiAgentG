"""Resolución de la interfaz de MultiAgentG.

El slice 7 (HTML + JS plano, 278 líneas) se **descartó** el 2026-09-17: la
interfaz es ahora **Agent Canvas** de AgentServer, vendida en `vendor/agent-canvas`
y construida por su propio `npm run build` (React 19 + Vite 8, SPA con
`ssr: false`).

Este módulo solo responde a la pregunta "¿dónde está el build?". No construye
nada: construir requiere Node >= 24 y ese paso es del usuario, no del arranque
del servidor.
"""

from __future__ import annotations

import os
from pathlib import Path

#: Variable de entorno para apuntar a un build distinto (tests, despliegues).
ENV_UI_DIR = "MAG_UI_DIR"

#: Subcarpeta del vendor donde queda el SPA construido.
BUILD_SUBDIR = "build"

#: Órdenes exactas para construir la interfaz, en un sitio y no en diez.
BUILD_COMMANDS = (
    "cd vendor/agent-canvas",
    "npm ci",
    "npm run build",
)


def vendored_dir() -> Path:
    """Raíz del árbol vendido de Agent Canvas.

    Orden de resolución: `MAG_UI_DIR` > `vendor/agent-canvas` colgando del
    checkout del repo. Se busca hacia arriba desde este fichero para que
    funcione tanto en un checkout (`src/multiagentg/ui/`) como instalado.
    """
    override = os.environ.get(ENV_UI_DIR)
    if override:
        return Path(override)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "vendor" / "agent-canvas"
        if candidate.is_dir():
            return candidate
    # Sin vendor materializado: se devuelve la ruta esperada para poder decir
    # exactamente qué falta en el mensaje de error.
    return Path(__file__).resolve().parents[3] / "vendor" / "agent-canvas"


def ui_dir() -> Path:
    """Directorio con el SPA construido (lo que se sirve en `/`)."""
    return vendored_dir() / BUILD_SUBDIR


def is_built() -> bool:
    """¿Hay build servible? Un `index.html` es la señal mínima suficiente."""
    return (ui_dir() / "index.html").is_file()


def build_hint() -> str:
    """Mensaje de error con las órdenes exactas, sin adivinar."""
    return (
        "La interfaz (Agent Canvas) no está construida en "
        f"{ui_dir()}. Construirla una vez:\n  " + "\n  ".join(BUILD_COMMANDS)
    )


__all__ = [
    "BUILD_COMMANDS",
    "BUILD_SUBDIR",
    "ENV_UI_DIR",
    "build_hint",
    "is_built",
    "ui_dir",
    "vendored_dir",
]
