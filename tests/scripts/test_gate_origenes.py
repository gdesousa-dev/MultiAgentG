"""Ninguna referencia de origen vuelve al árbol versionado sin que CI lo note.

Los términos prohibidos se construyen por partes: este fichero se comprueba a sí
mismo y no debe contener ninguno entero.
"""

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "gate_origenes.py"

componente = "don" + "ante"
MARCA = "Open" + "Hands"


def _repo(tmp_path: Path, ficheros: dict[str, str]) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for nombre, texto in ficheros.items():
        ruta = tmp_path / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


def _gate(raiz: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(raiz)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_marca_la_referencia_con_fichero_y_linea(tmp_path):
    repo = _repo(
        tmp_path,
        {
            "limpio.py": "x = 1\n",
            "mal.py": f"# uno\n# El {componente} hacía otra cosa\n",
        },
    )
    resultado = _gate(repo)
    assert resultado.returncode == 1
    assert "mal.py:2" in resultado.stdout
    assert "limpio.py" not in resultado.stdout


def test_la_marca_distingue_mayusculas_de_los_identificadores(tmp_path):
    repo = _repo(tmp_path, {"codigo.py": "import openhands.sdk\n"})
    assert _gate(repo).returncode == 0
    repo = _repo(tmp_path / "otro", {"doc.md": f"Basado en {MARCA}.\n"})
    resultado = _gate(repo)
    assert resultado.returncode == 1
    assert "doc.md:1" in resultado.stdout


def test_las_excepciones_legales_no_se_marcan(tmp_path):
    texto = f"Copyright de {MARCA} y del {DONANTE}\n"
    repo = _repo(
        tmp_path,
        {
            "LICENSE": texto,
            "THIRD_PARTY_NOTICES.md": texto,
            "LICENSES/Apache-2.0.txt": texto,
            "vendor/paquete/modulo.py": f"# {texto}",
        },
    )
    assert _gate(repo).returncode == 0


def test_el_repositorio_esta_limpio():
    resultado = _gate(RAIZ)
    assert resultado.returncode == 0, resultado.stdout
