"""Toda dependencia declarada en pyproject.toml se usa (P-035).

Una dependencia sin uso no es gratis: amplía la superficie de la cadena de
suministro, alarga la instalación y obliga a regenerar el lock por nada. Se
cuenta como uso un import en el código que corre en producción (`src/`,
`scripts/` y el servidor vendido); los tests tienen su grupo `dev`. El nombre
de la distribución no es el del módulo (Pillow se importa como `PIL`), así que
el mapa sale de los metadatos instalados.
"""

import re
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path

from packaging.requirements import Requirement

RAIZ = Path(__file__).resolve().parents[2]
CODIGO = ("src", "scripts", "vendor/openhands")

# Declaradas sin import directo, a propósito.
SIN_IMPORT_A_PROPOSITO = {
    # El PageRank de networkx las importa en ejecución y no las declara.
    "numpy": "networkx.pagerank",
    "scipy": "networkx.pagerank",
}


def _normalizar(nombre: str) -> str:
    return re.sub(r"[-_.]+", "-", nombre).lower()


def _modulos_por_distribucion() -> dict[str, set[str]]:
    modulos: dict[str, set[str]] = {}
    for modulo, distribuciones in packages_distributions().items():
        for distribucion in distribuciones:
            modulos.setdefault(_normalizar(distribucion), set()).add(modulo)
    return modulos


def _codigo_de_produccion() -> str:
    partes = []
    for raiz in CODIGO:
        partes.extend(
            fichero.read_text(encoding="utf-8", errors="replace")
            for fichero in (RAIZ / raiz).rglob("*.py")
        )
    return "\n".join(partes)


def dependencias_sin_uso(pyproject: Path) -> list[str]:
    """Las dependencias de `pyproject` que nadie importa en producción."""
    declaradas = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"][
        "dependencies"
    ]
    modulos = _modulos_por_distribucion()
    codigo = _codigo_de_produccion()
    sin_uso = []
    for linea in declaradas:
        nombre = _normalizar(Requirement(linea).name)
        if nombre in SIN_IMPORT_A_PROPOSITO:
            continue
        usada = any(
            re.search(
                rf"^\s*(?:import|from)\s+{re.escape(modulo)}(?:[\s.,]|$)",
                codigo,
                re.MULTILINE,
            )
            for modulo in modulos.get(nombre, ())
        )
        if not usada:
            sin_uso.append(nombre)
    return sorted(set(sin_uso))


def test_toda_dependencia_declarada_se_importa():
    assert dependencias_sin_uso(RAIZ / "pyproject.toml") == []


def test_las_excepciones_siguen_declaradas():
    declaradas = {
        _normalizar(Requirement(linea).name)
        for linea in tomllib.loads(
            (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
        )["project"]["dependencies"]
    }
    assert set(SIN_IMPORT_A_PROPOSITO) <= declaradas
