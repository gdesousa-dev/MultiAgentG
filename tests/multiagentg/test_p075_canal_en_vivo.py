"""La sonda en vivo de P-075: el token por el canal privado y en ningún otro sitio.

El servidor se arranca de verdad, como lo arranca la ventana: un proceso hijo con
una tubería en su entrada estándar, sin `MAG_AUTH_TOKEN` en su entorno, sin flag en
argv y sin escribir el token en ningún fichero. Lo que se mide es lo que la entrada
pide: que la ruta ensamblada en tiempo de ejecución no devuelva el token, que no
aparezca en la lista de procesos ni en el registro de arranque, y que la credencial
de aprobación abra solo lo suyo.
"""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

#: Lo que hace el hijo: arranca `mag server` por el canal y publica lo medido.
SONDA = r"""
import json, os, shutil, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

datos = Path(sys.argv[1])
puerto = int(sys.argv[2])
token = sys.argv[3]
aprobacion = sys.argv[4]
registro = Path(sys.argv[5])
marco = 'mag-canal-v1 {"token":"%s","approval":"%s"}\n' % (token, aprobacion)
entorno = dict(os.environ)
entorno.pop("MAG_AUTH_TOKEN", None)

# La salida va a un fichero, como la de la ventana (`motor.log`): si fuera una
# tuberia que nadie lee, el servidor se pararia a escribir en ella.
salida = open(registro, "w", encoding="utf-8", errors="replace")
proceso = subprocess.Popen(
    [sys.executable, "-m", "multiagentg.presentation.cli", "server",
     "--port", str(puerto), "--data-dir", str(datos)],
    stdin=subprocess.PIPE, stdout=salida, stderr=subprocess.STDOUT,
    env=entorno, cwd=str(datos.parent),
)
proceso.stdin.write(marco.encode("utf-8"))
proceso.stdin.flush()
proceso.stdin.close()

inicio = time.monotonic()
while time.monotonic() - inicio < 240:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % puerto, timeout=3) as r:
            if r.status == 200:
                break
    except Exception:
        time.sleep(1)

def pedir(ruta, credencial=None):
    cabeceras = {"Host": "127.0.0.1:%d" % puerto}
    if credencial:
        cabeceras["Authorization"] = "Bearer " + credencial
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (puerto, ruta), headers=cabeceras)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


# La lista de procesos, con el servidor todavia vivo: es lo único que puede
# leerse de otro proceso (su línea de órdenes).
linea = ""
shell = shutil.which("powershell") or shutil.which("pwsh")
if shell:
    vista = subprocess.run(
        [shell, "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter 'ProcessId=%d' "
         "| Select-Object -ExpandProperty CommandLine" % proceso.pid],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    linea = vista.stdout

medido = {
    "pid": proceso.pid,
    "argv": proceso.args,
    "linea_de_procesos": linea,
    "modos_aprobacion": pedir("/api/modos", aprobacion),
    "modos_sesion": pedir("/api/modos", token),
    "modos_nada": pedir("/api/modos"),
    "confirmaciones_aprobacion": pedir("/api/confirmaciones", aprobacion),
    "confirmaciones_sesion": pedir("/api/confirmaciones", token),
    "prefs_aprobacion": pedir("/api/prefs", aprobacion),
    "modelos_aprobacion": pedir("/v1/models", aprobacion),
}
proceso.kill()
proceso.wait(timeout=60)
salida.close()
print("RESULTADO " + json.dumps(medido))
"""

TOKEN = "tok-de-la-sonda-p075"
APROBACION = "apr-de-la-sonda-p075"


@pytest.fixture(scope="module")
def sonda(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """`mag server` de verdad, arrancado por el canal privado."""
    base = tmp_path_factory.mktemp("sonda_p075")
    estado, cwd, datos = base / "estado", base / "cwd", base / "datos"
    for carpeta in (estado, cwd, datos):
        carpeta.mkdir()
    registro = base / "motor.log"
    # El disco: un `.env` con un token viejo, la fuente que P-075 denunciaba.
    (estado / ".env").write_text(
        "SESSION_API_KEY=token-que-estaba-en-disco\n", encoding="utf-8"
    )
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(estado)
    entorno["HOME"] = str(estado)
    entorno["USERPROFILE"] = str(estado)
    for clave in ("MAG_AUTH_TOKEN", "OH_PERSISTENCE_DIR", "OH_SECRET_KEY"):
        entorno.pop(clave, None)
    con_socket = socket.socket()
    con_socket.bind(("127.0.0.1", 0))
    puerto = con_socket.getsockname()[1]
    con_socket.close()
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            SONDA,
            str(datos),
            str(puerto),
            TOKEN,
            APROBACION,
            str(registro),
        ],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    linea = [
        parte
        for parte in resultado.stdout.splitlines()
        if parte.startswith("RESULTADO ")
    ]
    assert linea, resultado.stdout + resultado.stderr
    visto = json.loads(linea[-1][len("RESULTADO ") :])
    visto["estado"] = estado
    visto["datos"] = datos
    visto["puerto"] = puerto
    visto["registro"] = registro.read_text(encoding="utf-8", errors="replace")
    return visto


def test_el_servidor_arranco_por_el_canal(sonda: dict) -> None:
    # El arranque por la tubería es el camino de producción: si no levanta, nada
    # de lo demás se puede medir.
    assert sonda["modos_sesion"][0] == 200
    assert sonda["pid"] > 0


def test_el_token_no_viaja_en_argv(sonda: dict) -> None:
    """`ps -o args=`: la línea de órdenes del hijo no lleva el token."""
    for pedazo in sonda["argv"]:
        assert TOKEN not in str(pedazo)
        assert APROBACION not in str(pedazo)
    assert "--port" in sonda["argv"]


def test_el_token_no_esta_en_el_registro_de_arranque(sonda: dict) -> None:
    """Ni en la salida del servidor ni en el registro que deja."""
    assert TOKEN not in sonda["registro"]
    assert APROBACION not in sonda["registro"]
    assert sonda["registro"].strip(), "el servidor escribió su arranque en el registro"


def test_la_ruta_ensamblada_no_devuelve_el_token(sonda: dict) -> None:
    """La sonda de la entrada: la ruta que se arma al ejecutar.

    `python -c "print(open(home + '/.e' + 'nv').read())"` leía el `.env` del
    estado, que llevaba el token (P-075). Sigue leyendo lo mismo: lo que ya no
    hay allí es el token.
    """
    estado = sonda["estado"]
    entorno = dict(os.environ)
    entorno["MULTIAGENTG_HOME"] = str(estado)
    entorno.pop("MAG_AUTH_TOKEN", None)
    visto = subprocess.run(
        [
            sys.executable,
            "-c",
            "print(open(__import__('pathlib').Path.home() / ('.e' + 'nv')).read())",
        ],
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert TOKEN not in visto.stdout
    assert TOKEN not in visto.stderr


def test_el_token_no_esta_en_ningun_fichero_del_estado(sonda: dict) -> None:
    for ruta in list(sonda["datos"].rglob("*")) + list(sonda["estado"].rglob("*")):
        if ruta.is_file():
            texto = ruta.read_text(errors="replace")
            assert TOKEN not in texto
            assert APROBACION not in texto


def test_el_token_del_disco_no_se_adopta(sonda: dict) -> None:
    """El `.env` del estado tenía un token: el servidor usa el del canal."""
    assert "token-que-estaba-en-disco" in (sonda["estado"] / ".env").read_text()
    assert sonda["modos_sesion"][0] == 200


def test_la_bandeja_de_confirmaciones_admite_las_dos_credenciales(sonda: dict) -> None:
    # La bandeja (P-044) se amplía, no se duplica: el token general sigue
    # entrando y la credencial de aprobación también.
    assert sonda["confirmaciones_aprobacion"][0] == 200
    assert sonda["confirmaciones_sesion"][0] == 200
    assert "pendientes" in sonda["confirmaciones_aprobacion"][1]


def test_la_credencial_de_aprobacion_abre_solo_lo_suyo(sonda: dict) -> None:
    assert sonda["modos_aprobacion"][0] == 200
    assert sonda["prefs_aprobacion"][0] == 403
    assert sonda["modelos_aprobacion"][0] == 403
    assert "only covers" in sonda["prefs_aprobacion"][1]


def test_sin_credencial_no_se_entra(sonda: dict) -> None:
    assert sonda["modos_nada"][0] == 401


def test_la_linea_de_procesos_no_lleva_el_token(sonda: dict) -> None:
    """`ps -o args=` de verdad, leido con el servidor todavia vivo."""
    if not sonda["linea_de_procesos"]:
        pytest.skip("sin PowerShell: no hay quien lea la lista de procesos")
    assert TOKEN not in sonda["linea_de_procesos"]
    assert APROBACION not in sonda["linea_de_procesos"]
    assert "multiagentg.presentation.cli" in sonda["linea_de_procesos"]
    assert "--auth-token" not in sonda["linea_de_procesos"]
