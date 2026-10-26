"""Un cálculo caro que los workers de pytest-xdist hacen UNA vez entre todos (P-102).

Un fixture de ámbito módulo lo construye cada worker que recibe un test del
módulo. La sonda de `test_vendor_git.py` tarda unos 14 minutos (cientos de `git`
con ganchos y `sh`); con ocho workers se lanzaban hasta ocho a la vez, sobre todo
en el runner de CI compartido, y esa carga hacía que un `git worktree add`
agotase su plazo. Aquí el primer worker que llega lo calcula y los demás esperan
su resultado, o su fallo, en una carpeta común de la ejecución.
"""

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest


def una_vez_por_ejecucion[T](
    carpeta: Path, calcular: Callable[[], T], espera_s: float
) -> T:
    """`calcular()` una sola vez entre todos los que pasen la misma `carpeta`.

    El resultado debe ser JSON. Quien crea la carpeta calcula; los demás esperan
    hasta `espera_s` y reciben lo mismo, o la misma causa si el cálculo falló.
    """
    resultado, fallo = carpeta / "resultado.json", carpeta / "fallo.txt"
    try:
        carpeta.mkdir(parents=True)
    except FileExistsError:
        hasta = time.monotonic() + espera_s
        while time.monotonic() < hasta:
            if resultado.exists():
                return json.loads(resultado.read_text(encoding="utf-8"))
            if fallo.exists():
                pytest.fail(
                    "falló el cálculo compartido, hecho por otro worker:\n"
                    + fallo.read_text(encoding="utf-8")
                )
            time.sleep(0.2)
        pytest.fail(f"el cálculo compartido no acabó en {espera_s:g} s")
    try:
        datos = calcular()
    except BaseException as error:
        fallo.write_text(str(error) or type(error).__name__, encoding="utf-8")
        raise
    parcial = carpeta / "resultado.tmp"
    parcial.write_text(json.dumps(datos), encoding="utf-8")
    os.replace(parcial, resultado)
    return datos
