"""El servidor vendido importa con lo que instala `uv sync --locked` (P-017).

Si falta una dependencia del vendor en el lock, el montaje cae en silencio a la
rama de reserva (`VENDOR_AVAILABLE = False`) y el producto arranca sin agente.
Se comprueba en un proceso aparte, con `vendor/` en la ruta como hace `mag`,
para no arrastrar los módulos del vendor al resto de la suite.
"""

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]

SONDA = (
    "from multiagentg.infrastructure.agent_server import agent_server as a;"
    "print(a.VENDOR_AVAILABLE, a._vendor_error)"
)


def test_el_vendor_importa_con_el_lock():
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA],
        cwd=RAIZ,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    ultima = (
        resultado.stdout.strip().splitlines()[-1] if resultado.stdout.strip() else ""
    )
    assert ultima == "True None", resultado.stdout + resultado.stderr
