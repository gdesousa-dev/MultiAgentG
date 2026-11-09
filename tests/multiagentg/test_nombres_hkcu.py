"""No test writes a Windows user (HKCU\\Environment) variable with a
hand-written name (P-105).

The CI runs the suite with `pytest -n auto`, so several xdist workers share the
machine's real HKCU\\Environment. Commit 619a05ba is what a shared name cost: one
worker's variable overwrote or read another's, and the leftover of a run killed
on the way poisoned the next run's assertion - a red push run on a green tree.
Every HKCU write in the suite takes its name from
`tests/scripts/test_install_mag.py::_nombre_de_prueba`, which embeds the xdist
worker, the pid and a random suffix. This sweep fails, listing the offenders, if
a write spells its variable name as a string literal, so the shared-name
regression cannot come back silently.
"""

import ast
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]

# HKCU user-variable writes reachable from tests, mapped to the argument
# position that carries the variable NAME. The value that gets set is never
# inspected; only the name is.
_ESCRITURAS: dict[tuple[str, str | None], int] = {
    ("winreg", "SetValueEx"): 1,  # (clave, nombre, reservado, tipo, valor)
    ("winreg", "DeleteValue"): 1,  # (clave, nombre)
    ("_crear_variable_de_usuario", None): 0,  # (nombre, valor)
    ("_set_user_variable", None): 0,  # (nombre, tipo, valor)
    ("_borrar_variable_de_usuario", None): 0,  # (nombre)
}


def _posicion_del_nombre(llamada: ast.Call) -> int | None:
    """The argument index holding the variable name, or `None` if the call does
    not write or delete a HKCU user variable."""
    funcion = llamada.func
    if isinstance(funcion, ast.Attribute) and isinstance(funcion.value, ast.Name):
        destino: tuple[str, str | None] = (funcion.value.id, funcion.attr)
    elif isinstance(funcion, ast.Name):
        destino = (funcion.id, None)
    else:
        return None
    return _ESCRITURAS.get(destino)


def _es_nombre_escrito(nodo: ast.AST) -> bool:
    return (
        isinstance(nodo, ast.Constant)
        and isinstance(nodo.value, str)
        and bool(nodo.value)
    )


def _lineas_con_nombre_a_pulmon(arbol: ast.AST) -> list[int]:
    """Lines where a HKCU user variable is written with a literal name."""
    lineas: list[int] = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Call):
            continue
        posicion = _posicion_del_nombre(nodo)
        if posicion is None or len(nodo.args) <= posicion:
            continue
        if _es_nombre_escrito(nodo.args[posicion]):
            lineas.append(nodo.lineno)
    return lineas


def test_no_hkcu_user_variable_is_written_with_a_literal_name() -> None:
    ficheros = sorted((RAIZ / "tests").rglob("*.py"))
    assert ficheros
    a_pulmon = [
        f"{ruta.relative_to(RAIZ).as_posix()}:{linea}"
        for ruta in ficheros
        for linea in _lineas_con_nombre_a_pulmon(ast.parse(ruta.read_text("utf-8")))
    ]
    assert not a_pulmon, (
        "an HKCU\\Environment user variable is written with a hand-written name: "
        "two `pytest -n` workers step on each other and a dead run's leftover "
        "poisons the next assertion (619a05ba, P-105). Take the name from "
        "tests/scripts/test_install_mag.py::_nombre_de_prueba, which carries the "
        "worker, the pid and a random suffix:\n" + "\n".join(a_pulmon)
    )


def test_the_sweep_tells_a_literal_name_from_a_per_worker_one() -> None:
    malo = ast.parse(
        "def test_a():\n"
        "    winreg.SetValueEx(clave, 'MAG_BRAIN_FIJO', 0, REG_SZ, 'verde')\n"
        "    _crear_variable_de_usuario('MAG_BRAIN_FIJO', 'verde')\n"
        "    _set_user_variable('MAG_BRAIN_FIJO', REG_SZ, 'verde')\n"
        "    _borrar_variable_de_usuario('MAG_BRAIN_FIJO')\n"
        "    winreg.DeleteValue(clave, 'MAG_BRAIN_FIJO')\n"
    )
    bueno = ast.parse(
        "def test_a():\n"
        "    winreg.SetValueEx(clave, nombre, 0, REG_SZ, 'verde')\n"
        "    _crear_variable_de_usuario(_nombre_de_prueba('MAG_BRAIN_X'), 'verde')\n"
        "    _crear_variable_de_usuario(nombre, 'verde')\n"
        "    _set_user_variable(nombre, REG_SZ, 'verde')\n"
        "    _borrar_variable_de_usuario(_NOMBRE_FIJO_DEMO)\n"
        "    winreg.DeleteValue(clave, nombre)\n"
        "    _crear_variable_de_usuario(nombres['base'], 'verde')\n"
    )
    assert _lineas_con_nombre_a_pulmon(malo) == [2, 3, 4, 5, 6]
    assert _lineas_con_nombre_a_pulmon(bueno) == []
