"""El servidor no deja que otro proceso del mismo usuario lea su entorno (P-075).

`prctl(PR_SET_DUMPABLE, 0)` se comprueba de verdad, con procesos hijos reales: uno
hace de servidor y otro, del mismo usuario, intenta abrir `/proc/<pid>/environ`.
Antes de la llamada lo lee (el control que hace significativa la prueba) y después
no. En Windows no hay `/proc` ni `prctl`: lo que corresponde allí es que la función
no haga nada, diga que no lo aplicó y el proceso siga funcionando igual.

Si la suite corre como superusuario, los dos hijos bajan a `nobody` antes de hacer
nada (el superusuario lee `/proc/<pid>/environ` de cualquiera), tras importar todo
lo que necesitan: `nobody` no puede entrar en el directorio del intérprete.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from multiagentg.infrastructure.proceso_privado import no_volcable

EN_LINUX = sys.platform.startswith("linux")
SRC = str(Path(__file__).resolve().parents[2] / "src")

#: Lo que los dos hijos hacen primero: importar y, si son root, bajar a `nobody`.
_BAJAR_PRIVILEGIOS = """
import ctypes, json, os, subprocess, sys
from multiagentg.infrastructure.proceso_privado import no_volcable

def volcable():
    if not sys.platform.startswith("linux"):
        return None
    return ctypes.CDLL(None).prctl(3, 0, 0, 0, 0)

if hasattr(os, "geteuid") and os.geteuid() == 0:
    os.setgid(65534)
    os.setuid(65534)
    if sys.platform.startswith("linux"):
        # Cambiar de usuario apaga el indicador; un proceso de usuario normal lo tiene.
        ctypes.CDLL(None).prctl(4, 1, 0, 0, 0)
"""

#: El dueño de `/proc/self/environ` es el usuario del proceso si es volcable y root si no.
_DUENO_DE_SU_ENTORNO = (
    'test "$(stat -c %u /proc/self/environ)" = "$(id -u)" && echo volcable'
    " || echo no_volcable"
)

_SERVIDOR = (
    _BAJAR_PRIVILEGIOS
    + """
print("listo", flush=True)
sys.stdin.readline()
antes = volcable()
aplicado = no_volcable()
despues = volcable()
hijo = None
if sys.platform.startswith("linux"):
    hijo = subprocess.run(
        ["sh", "-c", sys.argv[1]], capture_output=True, text=True
    ).stdout.strip()
print(json.dumps([antes, aplicado, despues, hijo]), flush=True)
sys.stdin.readline()
"""
)

_LECTOR = (
    _BAJAR_PRIVILEGIOS
    + """
try:
    with open(f"/proc/{sys.argv[1]}/environ", "rb") as fichero:
        datos = fichero.read()
    print("leido" if b"MAG_PRUEBA=secreto-de-la-prueba" in datos else "vacio")
except OSError as error:
    print("error", type(error).__name__)
"""
)


def _entorno() -> dict[str, str]:
    previo = os.environ.get("PYTHONPATH")
    return {
        **os.environ,
        "MAG_PRUEBA": "secreto-de-la-prueba",
        "PYTHONPATH": SRC if not previo else SRC + os.pathsep + previo,
    }


def _lanzar_servidor() -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", _SERVIDOR, _DUENO_DE_SU_ENTORNO],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_entorno(),
    )


def _leer_entorno_desde_otro_proceso(pid: int) -> str:
    salida = subprocess.run(
        [sys.executable, "-c", _LECTOR, str(pid)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=True,
        env=_entorno(),
    )
    return salida.stdout.strip()


def test_en_linux_el_proceso_queda_no_volcable_y_en_otra_plataforma_no_hace_nada():
    servidor = _lanzar_servidor()
    assert servidor.stdin is not None and servidor.stdout is not None
    try:
        assert servidor.stdout.readline().strip() == "listo"
        servidor.stdin.write("ya\n")
        servidor.stdin.flush()
        antes, aplicado, despues, del_hijo = json.loads(servidor.stdout.readline())
    finally:
        servidor.communicate("fin\n", timeout=60)
    if EN_LINUX:
        assert (antes, aplicado, despues) == (1, True, 0)
        # Un programa que el servidor lanza vuelve a ser volcable: el bash del
        # agente no se ve afectado.
        assert del_hijo == "volcable"
    else:
        assert (antes, aplicado, despues, del_hijo) == (None, False, None, None)


def test_otro_proceso_del_mismo_usuario_solo_lee_el_environ_antes_de_la_llamada():
    servidor = _lanzar_servidor()
    assert servidor.stdin is not None and servidor.stdout is not None
    try:
        assert servidor.stdout.readline().strip() == "listo"
        if EN_LINUX:
            # El control: sin la llamada, el mismo lector sí lee el token.
            assert _leer_entorno_desde_otro_proceso(servidor.pid) == "leido"
        servidor.stdin.write("ya\n")
        servidor.stdin.flush()
        _, aplicado, _, _ = json.loads(servidor.stdout.readline())
        assert aplicado is EN_LINUX
        if EN_LINUX:
            assert _leer_entorno_desde_otro_proceso(servidor.pid) == (
                "error PermissionError"
            )
    finally:
        servidor.communicate("fin\n", timeout=60)


def test_si_el_nucleo_no_lo_admite_devuelve_false_sin_lanzar(monkeypatch):
    import ctypes

    def sin_libc(*args, **kwargs):
        raise OSError("sin libc")

    monkeypatch.setattr(ctypes, "CDLL", sin_libc)
    assert no_volcable() is False
