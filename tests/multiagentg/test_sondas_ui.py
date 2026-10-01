"""Las sondas de solo lectura que la propia interfaz lanza por la ruta bash.

La interfaz (Agent Canvas) consulta al servidor con comandos fijos: lista los
ficheros del espacio de trabajo, mira si hay commits y de qué remoto y rama
es el repositorio, y comprueba si la CLI de un proveedor tiene sesión. Son
lecturas y nadie las teclea: si la puerta de ejecución las pidiera confirmar,
la interfaz dejaría de funcionar con el modo por defecto.

Se reconocen por texto exacto, no por estructura: la pipeline del listado y el
guion de git no se pueden jurar de solo lectura con el clasificador (caen a
UNKNOWN), pero son cadenas fijas del código vendido. El test lee ese código y
falla si una de ellas cambia, porque entonces la interfaz volvería a pedir
confirmación en silencio.
"""

import ast
import re
from pathlib import Path

import pytest

from multiagentg.domain.commands.sondas import SONDAS_UI, es_sonda_de_ui

RAIZ = Path(__file__).resolve().parents[2]
CANVAS = RAIZ / "vendor" / "agent-canvas" / "src"


def _leer(ruta: str) -> str:
    return (CANVAS / ruta).read_text(encoding="utf-8")


def _literal(texto: str) -> str:
    """El valor de un literal de cadena de JS con las mismas escapadas que Python."""
    return ast.literal_eval(texto.strip().rstrip(","))


def _guion_git_info() -> str:
    fuente = _leer("hooks/query/use-local-git-info.ts")
    bloque = re.search(
        r"const GIT_INFO_COMMAND = \[\n(.*?)\n\]\.join\(\"\\n\"\);", fuente, re.S
    )
    assert bloque, "la interfaz ya no define GIT_INFO_COMMAND como lista unida"
    lineas = [linea for linea in bloque.group(1).split("\n") if linea.strip()]
    return "\n".join(_literal(linea) for linea in lineas)


def _listado_de_ficheros() -> str:
    fuente = _leer("hooks/query/use-workspace-files.ts")
    tope = re.search(r"const MAX_FILES = (\d+);", fuente)
    excluidos = re.search(r"const EXCLUDED_DIRS = \[\n(.*?)\n\];", fuente, re.S)
    plantilla = re.search(r"return `(find \. .*?)`;", fuente)
    assert tope and excluidos and plantilla, "el listado de ficheros cambió de forma"
    directorios = [_literal(d) for d in excluidos.group(1).split("\n") if d.strip()]
    poda = " -o ".join(f"-name '{d}' -prune" for d in directorios)
    texto = plantilla.group(1)
    texto = texto.replace("${pruneExpr}", poda).replace("${MAX_FILES}", tope.group(1))
    return texto.replace("\\\\", "\\")


def test_el_listado_de_ficheros_de_la_interfaz_es_una_sonda():
    assert es_sonda_de_ui(_listado_de_ficheros())


def test_el_guion_de_git_de_la_interfaz_es_una_sonda():
    assert es_sonda_de_ui(_guion_git_info())


def test_la_comprobacion_de_commits_de_la_interfaz_es_una_sonda():
    assert "git rev-parse --verify HEAD" in _leer("hooks/query/use-has-git-commits.ts")
    assert es_sonda_de_ui("git rev-parse --verify HEAD")


@pytest.mark.parametrize(
    "comando",
    [
        "claude auth status --json",
        "codex login status",
        'test -f "$HOME/.gemini/oauth_creds.json" && echo present || echo absent',
    ],
)
def test_las_sondas_de_sesion_de_los_proveedores_de_la_interfaz(comando):
    assert comando in _leer("api/acp-service/acp-service.api.ts")
    assert es_sonda_de_ui(comando)


@pytest.mark.parametrize(
    "comando",
    [
        "",
        "ls",
        "git rev-parse --verify HEAD; touch x",
        "git rev-parse --verify HEAD && rm -rf x",
        "git rev-parse --verify HEAD\n",
        " git rev-parse --verify HEAD",
        "git rev-parse --verify HEAD > fuera.txt",
        "rm -rf /",
        "claude auth status --json | sh",
    ],
)
def test_solo_el_texto_exacto_es_sonda(comando):
    assert not es_sonda_de_ui(comando)


def test_son_seis_sondas_y_ninguna_esta_vacia():
    assert len(SONDAS_UI) == 6
    assert all(isinstance(s, str) and s for s in SONDAS_UI)
