"""La salida de texto de un subproceso se lee como la escribe el hijo.

Varios tests lanzan un hijo de verdad (`mag server`, una sonda con el árbol
vendido, un script de `scripts/`) y leen su salida con `text=True`. Dos
defectos, medidos el 2026-11-07 sobre una `origin/main` limpia:

1. **El que mata.** Sin `errors="replace"`, el hilo lector decodifica con la
   página de códigos de la máquina (cp1252 en Windows) y muere con
   `UnicodeDecodeError` cuando el hijo imprime un byte que cp1252 no tiene
   (0x81, 0x8f, 0x90, 0x9d...), como el de un emoji de variación. Llega lejos
   de la causa, como `PytestUnhandledThreadExceptionWarning`.
   `errors="replace"` es el arreglo, y vale para cualquier hijo.
2. **El que corrompe.** Forzar `encoding="utf-8"` donde el hijo escribe la
   página de códigos de la consola (PowerShell, un `.sh`, `tasklist`)
   devuelve `U+FFFD` en lugar del acento. Ahí el correcto es el de la máquina,
   que es justo lo que el hijo usó.

`git` y los hijos Python nuestros escriben UTF-8 (`git`, medido: el autor de un
commit sale como bytes UTF-8), así que ésos sí lo declaran. El hijo Python es
nuestro, pero su codificación de salida depende de la máquina
(`PYTHONIOENCODING` o la consola), así que cuando un assert compara texto con
acentos el hijo se fija con `-X utf8`: ver `_run` de
`tests/scripts/test_pytest_annotations.py`.
"""

import ast
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
LANZA = {"run", "Popen", "call", "check_output"}

#: Por fichero, los hijos que escriben la pagina de codigos de la consola.
#: Se identifica al hijo por su expresion (no por linea: los numeros se mueven).
LECTURA_LOCAL = {
    "tests/multiagentg/test_ejecutor_python.py": ("tasklist",),
    "tests/scripts/test_ci_scripts.py": (
        "_shell_interpreter()",
        "_powershell_interpreter()",
    ),
    "tests/scripts/test_install_mag.py": ("_powershell_del_instalador()",),
    "tests/scripts/test_powershell_cache.py": ("shell",),
    "tests/scripts/test_runner_propio.py": ("pwsh",),
    "tests/scripts/test_telemetria_powershell.py": ("_pwsh()",),
    "tests/scripts/test_workflow_loop_post_pr.py": ("pwsh",),
}


def _es_lectura_de_texto(llamada: ast.Call) -> bool:
    for kw in llamada.keywords:
        if kw.arg == "text" and isinstance(kw.value, ast.Constant) and kw.value.value:
            return True
        if (
            kw.arg == "universal_newlines"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value
        ):
            return True
    return False


def _valor(llamada: ast.Call, nombre: str):
    for kw in llamada.keywords:
        if kw.arg == nombre and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


def _cabeza(llamada: ast.Call) -> str | None:
    """El primer elemento del comando, tal como esta escrito en el fuente."""
    if not llamada.args:
        return None
    primero = llamada.args[0]
    if isinstance(primero, ast.List) and primero.elts:
        primero = primero.elts[0]
    if isinstance(primero, ast.Constant) and isinstance(primero.value, str):
        return primero.value
    return ast.unparse(primero)


def _literal_de_consola(llamada: ast.Call) -> bool:
    """El comando es un nombre de programa escrito a palo seco (`tasklist`)."""
    if not llamada.args:
        return False
    primero = llamada.args[0]
    if not (isinstance(primero, ast.List) and primero.elts):
        return False
    cabeza = primero.elts[0]
    return (
        isinstance(cabeza, ast.Constant)
        and isinstance(cabeza.value, str)
        and cabeza.value not in {"git", sys.executable}
    )


def _locales() -> set[str]:
    """`fichero::hijo` declarados como de pagina de codigos de consola."""
    return {
        f"{fichero}::{hijo}"
        for fichero, hijos in LECTURA_LOCAL.items()
        for hijo in hijos
    }


def _llamadas() -> list[tuple[str, ast.Call]]:
    halladas = []
    for ruta in sorted(RAIZ.joinpath("tests").rglob("*.py")):
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.Call):
                continue
            funcion = nodo.func
            if not (
                isinstance(funcion, ast.Attribute)
                and isinstance(funcion.value, ast.Name)
                and funcion.value.id == "subprocess"
                and funcion.attr in LANZA
            ):
                continue
            halladas.append((ruta.relative_to(RAIZ).as_posix(), nodo))
    return halladas


def test_toda_lectura_de_texto_sobrevive_a_un_byte_que_cp1252_no_tiene():
    """`errors="replace"`: sin el, el hilo lector muere, sea cual sea el hijo."""
    sin_replace = [
        f"{relativa}:{llamada.lineno}"
        for relativa, llamada in _llamadas()
        if _es_lectura_de_texto(llamada) and _valor(llamada, "errors") != "replace"
    ]
    assert not sin_replace, (
        'estas lecturas de texto no llevan `errors="replace"`: un byte raro del '
        f"hijo mata su hilo lector ({', '.join(sin_replace)})"
    )


def test_utf8_solo_donde_el_hijo_lo_escribe():
    """Forzar UTF-8 en un hijo de consola devuelve `U+FFFD`, no el acento."""
    forzados = [
        f"{relativa}:{llamada.lineno} ({_cabeza(llamada)})"
        for relativa, llamada in _llamadas()
        if _es_lectura_de_texto(llamada)
        and _valor(llamada, "encoding") == "utf-8"
        and (
            _literal_de_consola(llamada)
            or f"{relativa}::{_cabeza(llamada)}" in _locales()
        )
    ]
    assert not forzados, (
        "estas lecturas fuerzan UTF-8 en un hijo que escribe la pagina de codigos "
        'de la consola: quita `encoding` y deja `errors="replace"` '
        f"({', '.join(forzados)})"
    )


def test_la_lista_de_hijos_de_consola_no_arrastra_entradas_muertas():
    vivas = {
        f"{relativa}::{_cabeza(llamada)}"
        for relativa, llamada in _llamadas()
        if _es_lectura_de_texto(llamada) and _valor(llamada, "encoding") != "utf-8"
    }
    obsoletas = _locales() - vivas
    assert not obsoletas, (
        "estas entradas de LECTURA_LOCAL ya leen UTF-8 o ya no existen: "
        f"{sorted(obsoletas)}"
    )
