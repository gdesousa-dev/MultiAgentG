"""Ningún test acota un tiempo medido con un número suelto (P-102).

`assert time.monotonic() - inicio < 2.5` se rompe cuando el equipo está cargado y
el código no ha cambiado: el runner de CI comparte máquina con otros runners y
compilaciones. La cota se escribe con los nombres de `plazos.py`
(`RETENCION_S`, `MARGEN_S`, o relativa a un plazo del propio test), que dicen de
dónde sale el margen. Esto recorre los tests y falla con la lista de los que
quedan.
"""

import ast
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
RELOJES = {"monotonic", "perf_counter", "time"}
MENOR = (ast.Lt, ast.LtE)
MAYOR = (ast.Gt, ast.GtE)


def _llama_a_un_reloj(nodo: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "time"
        and n.func.attr in RELOJES
        for n in ast.walk(nodo)
    )


def _es_numero(nodo: ast.AST) -> bool:
    return (
        isinstance(nodo, ast.Constant)
        and isinstance(nodo.value, int | float)
        and not isinstance(nodo.value, bool)
    )


def _lineas_con_cota_suelta(arbol: ast.AST) -> list[int]:
    """Líneas donde un tiempo medido se compara por arriba con un número literal."""
    # Nombres que guardan un tiempo medido: `espera = time.monotonic() - inicio`.
    medidos = {
        destino.id
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Assign) and _llama_a_un_reloj(nodo.value)
        for destino in nodo.targets
        if isinstance(destino, ast.Name)
    }

    def es_tiempo(nodo: ast.AST) -> bool:
        return _llama_a_un_reloj(nodo) or any(
            isinstance(n, ast.Name) and n.id in medidos for n in ast.walk(nodo)
        )

    lineas = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Compare):
            continue
        izquierda = nodo.left
        for operador, derecha in zip(nodo.ops, nodo.comparators, strict=True):
            tope_a_la_derecha = isinstance(operador, MENOR) and _es_numero(derecha)
            tope_a_la_izquierda = isinstance(operador, MAYOR) and _es_numero(izquierda)
            medido = izquierda if tope_a_la_derecha else derecha
            if (tope_a_la_derecha or tope_a_la_izquierda) and es_tiempo(medido):
                lineas.append(nodo.lineno)
            izquierda = derecha
    return lineas


def test_ningun_test_acota_un_tiempo_medido_con_un_numero_suelto() -> None:
    ficheros = sorted((RAIZ / "tests").rglob("*.py"))
    assert ficheros
    sueltas = [
        f"{ruta.relative_to(RAIZ).as_posix()}:{linea}"
        for ruta in ficheros
        for linea in _lineas_con_cota_suelta(ast.parse(ruta.read_text("utf-8")))
    ]
    assert not sueltas, (
        "cota de tiempo con número suelto; usa las de tests/multiagentg/plazos.py "
        "o una relativa al plazo del test:\n" + "\n".join(sueltas)
    )


def test_la_comprobacion_distingue_cotas_sueltas_de_cotas_con_nombre() -> None:
    malo = ast.parse(
        "import time\n"
        "def test_a():\n"
        "    inicio = time.monotonic()\n"
        "    espera = time.monotonic() - inicio\n"
        "    assert espera < 2.5\n"
        "    assert time.monotonic() - inicio < 10\n"
        "    assert 0.9 <= espera < 10\n"
        "    assert 1 > espera\n"
    )
    bueno = ast.parse(
        "import time\n"
        "def test_a():\n"
        "    inicio = time.monotonic()\n"
        "    espera = time.monotonic() - inicio\n"
        "    assert 0.9 <= espera < 1.0 + MARGEN_S\n"
        "    assert espera < RETENCION_S\n"
        "    assert 0 < len('x') <= 10\n"
    )
    assert _lineas_con_cota_suelta(malo) == [5, 6, 7, 8]
    assert _lineas_con_cota_suelta(bueno) == []
