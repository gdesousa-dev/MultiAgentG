"""Avisos de terceros: `THIRD_PARTY_NOTICES.md` cubre cada licencia declarada.

Los ficheros de `src/multiagentg` con código de terceros modificado llevan, en
sus dos primeras líneas, el titular, la licencia y la nota de modificación:

    # Copyright (c) <titular>. Licencia <MIT|Apache-2.0>.
    # Modificado respecto al original. Ver THIRD_PARTY_NOTICES.md.

Aquí se comprueba que el fichero de avisos existe en la raíz del repo y que cada
licencia declarada en una cabecera tiene su sección en él.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NOTICES = REPO / "THIRD_PARTY_NOTICES.md"
SRC = REPO / "src" / "multiagentg"

LICENCIAS_PERMITIDAS = {"MIT", "Apache-2.0"}
PRIMERA_LINEA = re.compile(
    r"^# Copyright \(c\) (?P<titular>.+?)\. Licencia (?P<licencia>[A-Za-z0-9][A-Za-z0-9.-]*?)\.$"
)
SEGUNDA_LINEA = "# Modificado respecto al original. Ver THIRD_PARTY_NOTICES.md."


def _cabeceras() -> list[tuple[Path, str]]:
    """Cada fichero de `src/multiagentg` con cabecera de terceros y su licencia."""
    encontradas: list[tuple[Path, str]] = []
    for path in sorted(SRC.rglob("*.py")):
        primeras = path.read_text(encoding="utf-8").splitlines()[:2]
        if len(primeras) < 2:
            continue
        coincide = PRIMERA_LINEA.match(primeras[0])
        if coincide is None:
            continue
        assert primeras[1] == SEGUNDA_LINEA, (
            f"{path.relative_to(REPO).as_posix()}: la segunda línea de la cabecera "
            f"debería ser {SEGUNDA_LINEA!r}, no {primeras[1]!r}"
        )
        encontradas.append((path, coincide["licencia"]))
    return encontradas


def test_el_fichero_de_avisos_existe_en_la_raiz() -> None:
    assert NOTICES.is_file(), "falta THIRD_PARTY_NOTICES.md en la raíz del repo"
    assert NOTICES.read_text(encoding="utf-8").strip(), "THIRD_PARTY_NOTICES.md vacío"


def test_el_fichero_de_avisos_tiene_una_seccion_por_licencia() -> None:
    texto = NOTICES.read_text(encoding="utf-8")
    for licencia in sorted(LICENCIAS_PERMITIDAS):
        seccion = re.compile(rf"^#+ .*\b{re.escape(licencia)}\b", re.MULTILINE)
        assert seccion.search(texto), f"sin sección para la licencia {licencia}"


def test_hay_ficheros_con_cabecera_de_terceros() -> None:
    """Sin esto, la comprobación de abajo pasaría en vacío."""
    assert _cabeceras(), "ningún fichero de src/multiagentg lleva cabecera de terceros"


def test_cada_licencia_declarada_en_una_cabecera_esta_en_los_avisos() -> None:
    texto = NOTICES.read_text(encoding="utf-8")
    for path, licencia in _cabeceras():
        nombre = path.relative_to(REPO).as_posix()
        assert licencia in LICENCIAS_PERMITIDAS, f"{nombre}: licencia {licencia!r}"
        seccion = re.compile(rf"^#+ .*\b{re.escape(licencia)}\b", re.MULTILINE)
        assert seccion.search(texto), (
            f"{nombre}: THIRD_PARTY_NOTICES.md no tiene sección para {licencia}"
        )
