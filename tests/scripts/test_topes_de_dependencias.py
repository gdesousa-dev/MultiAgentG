"""Every range in pyproject.toml carries an upper bound (P-035).

A bare `>=` lets a new major arrive silently with `uv lock`, and then the whole
tree is resolved again without anybody deciding it: the lock changes, the pinned
transitives change and nobody reads the diff. The rule this file guards is the
one the 2026-10-26 fix applied: each range ends in `<next major>` of the version
the lock resolves (see the comment at the top of `dependencies` in
`pyproject.toml`), so a new major is a decision and not an accident.

The guard reads the same file the resolver reads: `project.dependencies`, every
extra in `project.optional-dependencies` and every group in
`dependency-groups`. An exact pin (`==`) is already bounded.
"""

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

RAIZ = Path(__file__).resolve().parents[2]

# Operators that already bound the range from above.
ACOTADOS = frozenset({"<", "<=", "~=", "==", "==="})

# Spot checks so a typo in the section walk cannot make this test vacuous.
ESPERADOS = {"anyio", "pytest", "torch", "grpcio"}
SECCIONES_ESPERADAS = {
    "project.dependencies",
    "optional-dependencies.voice",
    "optional-dependencies.voice_local",
    "dependency-groups.dev",
}


def _secciones(pyproject: Path) -> list[tuple[str, str]]:
    """Every declared requirement, as (section, original line)."""
    datos = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    proyecto = datos["project"]
    secciones = [
        ("project.dependencies", linea) for linea in proyecto.get("dependencies", [])
    ]
    for extra, lineas in proyecto.get("optional-dependencies", {}).items():
        secciones.extend((f"optional-dependencies.{extra}", linea) for linea in lineas)
    for grupo, lineas in datos.get("dependency-groups", {}).items():
        secciones.extend((f"dependency-groups.{grupo}", linea) for linea in lineas)
    return secciones


def rangos_sin_techo(pyproject: Path) -> list[str]:
    """The requirements whose range has a floor but no ceiling."""
    sin_techo = []
    for seccion, linea in _secciones(pyproject):
        requisito = Requirement(linea)
        if not requisito.specifier:
            continue
        operadores = {especificacion.operator for especificacion in requisito.specifier}
        if operadores & ACOTADOS:
            continue
        sin_techo.append(f"{seccion}: {linea}")
    return sin_techo


def test_ninguna_dependencia_queda_sin_techo():
    assert rangos_sin_techo(RAIZ / "pyproject.toml") == []


def test_el_recorrido_lee_las_cuatro_secciones():
    secciones = _secciones(RAIZ / "pyproject.toml")
    nombres = {Requirement(linea).name.lower() for _, linea in secciones}
    assert len(secciones) >= 55
    assert nombres >= ESPERADOS
    assert {seccion for seccion, _ in secciones} >= SECCIONES_ESPERADAS
