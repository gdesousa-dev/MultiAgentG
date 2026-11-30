"""The live probe of B-35: a permissioned key against a real `mag server`.

The probe starts the server the way the window does --a child process with a
pipe on its standard input, no `MAG_AUTH_TOKEN`, no flag in argv-- and asks
the four things the parity row asks for, against the running server, with a
FALSE key minted inside the probe (its value never travels in any argv of the
server):

- a read-only key reads and is refused what writes;
- revocation takes effect ON THE NEXT REQUEST, with the same server: no
  restart, no reload, no second process;
- the value of the key is not in the server's argv, not in its process line,
  not in its startup log and not in any file of the state folder.

The key is created inside the probe against the state folder the server is
told about (`MULTIAGENTG_HOME`), which is the folder the registry is read
from at request time --and that read is the whole of why a revocation is
immediate.
"""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

#: What the child does: creates the key, starts the server through the private
#: channel, measures with the key, revokes it and measures again. The value is
#: born and dies inside this process: it is in no argv of anyone.
SONDA = r"""
import json, os, shutil, subprocess, sys, time, urllib.error, urllib.request
from datetime import timedelta
from datetime import datetime, UTC
from pathlib import Path

sys.path.insert(0, os.environ["PYTHONPATH"])
from multiagentg.domain.clave_api import SOLO_LECTURA, RESTRINGIDO
from multiagentg.infrastructure.cerebros import claves_api

datos = Path(sys.argv[1])
puerto = int(sys.argv[2])
token_entrada = sys.argv[3]
estado = Path(sys.argv[4])
registro = Path(sys.argv[5])

# La clave nace aquí: solo este proceso la conoce.
LECTOR = "lector"
ESCRITOR = "escritor"
valor_lector = claves_api.crear(estado, LECTOR, SOLO_LECTURA)
valor_escritor = claves_api.crear(
    estado,
    ESCRITOR,
    RESTRINGIDO,
    rutas=("/v1/chat/completions",),
    metodos=("POST",),
    caduca_en=(datetime.now(UTC) + timedelta(days=1)),
)
entorno = dict(os.environ)
entorno.pop("MAG_AUTH_TOKEN", None)
marco = 'mag-canal-v1 {"token":"%s"}\n' % token_entrada
salida = open(registro, "w", encoding="utf-8", errors="replace")
proceso = subprocess.Popen(
    [sys.executable, "-m", "multiagentg.presentation.cli", "server",
     "--port", str(puerto), "--data-dir", str(datos)],
    stdin=subprocess.PIPE, stdout=salida, stderr=subprocess.STDOUT,
    env=entorno, cwd=str(datos),
)
proceso.stdin.write(marco.encode("utf-8"))
proceso.stdin.flush()
proceso.stdin.close()
entorno_servidor = entorno

inicio = time.monotonic()
while time.monotonic() - inicio < 300:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % puerto, timeout=3) as r:
            if r.status == 200:
                break
    except Exception:
        time.sleep(1)

def pedir(ruta, credencial=None, metodo="GET", cuerpo=None):
    cabeceras = {"Host": "127.0.0.1:%d" % puerto}
    if credencial:
        cabeceras["Authorization"] = "Bearer " + credencial
    datos_a_enviar = None
    if cuerpo is not None:
        datos_a_enviar = json.dumps(cuerpo).encode("utf-8")
        cabeceras["Content-Type"] = "application/json"
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (puerto, ruta),
        data=datos_a_enviar, headers=cabeceras, method=metodo,
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")

TURNO = {"messages": [{"role": "user", "content": "hola"}]}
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
    "argv": proceso.args,
    "entorno_servidor": {k: v for k, v in entorno_servidor.items() if k != "PATH"},
    "linea_de_procesos": linea,
    "lectura_lee": pedir("/api/uso/v1", valor_lector),
    "lectura_escribe": pedir("/v1/chat/completions", valor_lector, "POST", TURNO),
    "escritura_escribe": pedir("/v1/chat/completions", valor_escritor, "POST", TURNO),
    "escritura_lee": pedir("/api/uso/v1", valor_escritor),
    "sin_credencial": pedir("/v1/chat/completions", None, "POST", TURNO),
}
# La revocación, con el servidor vivo y sin tocarlo.
medido["revocacion"] = claves_api.revocar(estado, LECTOR)
medido["revocada_despues"] = pedir("/api/uso/v1", valor_lector)
medido["revocada_dos_veces"] = pedir("/api/uso/v1", valor_lector)
proceso.kill()
proceso.wait(timeout=60)
salida.close()
print("RESULTADO " + json.dumps(medido, default=str))
"""

TOKEN = "tok-de-la-sonda-b35"


@pytest.fixture(scope="module")
def sonda(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """`mag server` de verdad, con dos claves con permiso creadas antes de medir."""
    base = tmp_path_factory.mktemp("sonda_b35")
    estado, cwd, datos = base / "estado", base / "cwd", base / "datos"
    for carpeta in (estado, cwd, datos):
        carpeta.mkdir()
    registro = base / "motor.log"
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
            str(estado),
            str(registro),
        ],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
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


def test_la_clave_de_solo_lectura_lee_y_no_escribe(sonda: dict) -> None:
    assert sonda["lectura_lee"][0] not in (401, 403), sonda["lectura_lee"]
    # Sin brains.toml en el estado la ruta de lectura contesta 500 después de
    # autenticar: la auth pasó, que es lo que se mide.
    assert sonda["lectura_lee"][0] in (200, 404, 422, 500)
    estado, texto = sonda["lectura_escribe"]
    assert estado == 403
    assert "scope" in texto.lower()


def test_el_ambito_restringido_hace_lo_que_dice(sonda: dict) -> None:
    assert sonda["escritura_escribe"][0] in (200, 404, 422, 500)
    assert sonda["escritura_lee"][0] == 403


def test_la_revocacion_surte_en_la_siguiente_peticion(sonda: dict) -> None:
    """El mismo servidor, sin rearrancar: la clave revocada ya no entra."""
    assert sonda["revocacion"] is True
    assert sonda["revocada_despues"][0] == 401
    assert sonda["revocada_dos_veces"][0] == 401


def test_sin_credencial_sigue_siendo_401(sonda: dict) -> None:
    """P-114: lo que cuelga de la puerta propia es 401, nunca 404."""
    assert sonda["sin_credencial"][0] == 401


def test_el_valor_no_viaja_en_argv_ni_en_el_entorno_del_servidor(sonda: dict) -> None:
    """La marca de una clave nuestra en cualquier pedazo de la línea de órdenes
    del servidor, o en el entorno con el que arrancó, sería material de clave
    fuera del único sitio donde puede vivir."""
    for pedazo in sonda["argv"]:
        assert "magpk_" not in str(pedazo)
    assert "--port" in sonda["argv"]
    assert TOKEN not in json.dumps(sonda["argv"], default=str)
    # El entorno con el que arrancó el servidor tampoco la lleva.
    for valor in sonda["entorno_servidor"].values():
        assert "magpk_" not in str(valor)


def test_la_linea_de_procesos_no_lleva_el_valor(sonda: dict) -> None:
    if not sonda["linea_de_procesos"]:
        pytest.skip("sin PowerShell: no hay quien lea la lista de procesos")
    assert "magpk_" not in sonda["linea_de_procesos"]
    assert TOKEN not in sonda["linea_de_procesos"]
    assert "multiagentg.presentation.cli" in sonda["linea_de_procesos"]


def test_el_registro_de_arranque_no_lleva_el_valor(sonda: dict) -> None:
    assert sonda["registro"].strip(), "el servidor escribió su arranque"
    assert "magpk_" not in sonda["registro"]
    assert TOKEN not in sonda["registro"]


def test_el_valor_no_esta_en_ningun_fichero_del_estado(sonda: dict) -> None:
    for ruta in list(sonda["datos"].rglob("*")) + list(sonda["estado"].rglob("*")):
        if ruta.is_file():
            assert "magpk_" not in ruta.read_text(errors="replace"), ruta
