"""El proceso de una corrida no deja su clave de servidor en `/proc` (P-075).

La corrida es un proceso del producto que hereda del despachador la clave con la
que llama al servidor (`SESSION_API_KEY`, `backend.build_env_vars`), así que es
uno de los pocos hijos que sí llevan un secreto en su entorno. En Linux se marca
como no volcable al nacer, que es la defensa que `mag server` ya usa para sí
mismo (ADR-0046).
"""

import os
import subprocess
import sys
from pathlib import Path

from multiagentg.infrastructure.automatizaciones.ejecutor import _entorno_de_la_corrida

RAIZ = Path(__file__).resolve().parents[2]
LANZADOR = (
    RAIZ / "src" / "multiagentg" / "infrastructure" / "automatizaciones" / "lanzador.py"
)


def test_el_lanzador_marca_el_proceso_como_no_volcable():
    """La llamida está en el código, no en la intención."""
    texto = LANZADOR.read_text(encoding="utf-8")
    assert "no_volcable" in texto
    assert "if no_volcable is not None:" in texto


def test_el_lanzador_arranca_sin_romperse_con_el_paquete_importable(tmp_path: Path):
    # Con `src` en el path, el import guarda está resuelto y el lanzador sigue
    # haciendo su trabajo: sin `main.py` sale con su código de uso, no con un
    # `ImportError`.
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    corrida = tmp_path / "corrida"
    corrida.mkdir()
    visto = subprocess.run(
        [sys.executable, str(LANZADOR), str(corrida)],
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert visto.returncode == 2
    assert "falta main.py" in visto.stderr


def test_el_entorno_de_la_corrida_lleva_el_src_del_producto(tmp_path: Path):
    entorno = _entorno_de_la_corrida({"SESSION_API_KEY": "x"}, tmp_path / "vendor")
    assert str(RAIZ / "src") in entorno["PYTHONPATH"].split(os.pathsep)
    assert str(tmp_path / "vendor") in entorno["PYTHONPATH"].split(os.pathsep)
    assert entorno["SESSION_API_KEY"] == "x"
