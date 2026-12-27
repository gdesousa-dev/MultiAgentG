"""The relay restart of B-15: how a persisted knob reaches the server that runs.

The audit row of B-15 is about the COMMAND, not only about the module behind it:
`mag server set/unset env|hostname|cors` has to persist, to restart the server
that is running, to never print the value it stored, and to be a no-op when
there is no change. This file measures the command; `test_b15_server_env.py`
measures the module it writes through.

The restart is the only part that needs a real server, so the probe starts one
the way the window does --a child process, a pipe on its standard input, no
`MAG_AUTH_TOKEN`, no flag in argv-- and then types the command. What it measures,
per row:

- the value is in the state file the product points the user at, and the value
  is in NONE of the streams the command or the server write (stdout, stderr and
  the server's own log);
- with a server running, a change leaves the previous process dead and another
  one alive, and `/api/server_info` --the public probe the window polls-- names
  a different run id, which is the only way to say "this is another process"
  without reading a pid that belongs to another process;
- a change that changes nothing writes nothing and restarts nothing: an empty
  value, a value already stored and a variable that was never there.

The token of the probe never travels in any argv, in any file of the state
folder or in any printed line (P-075), and the credentials of the restart --
the session token and the approval credential-- reach the replacement over the
same private channel the launcher used, never over the route that asks.
"""

import io
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import create_app, entorno_servidor, relevo
from multiagentg.presentation import cli
from tests.multiagentg.permisos_fichero import solo_del_dueno
from tests.multiagentg.plazos import PLAZO_HOLGADO_S, PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

#: The variable and the value of the probe. The value is text: a credential has
#: its own store (`mag secreto`) and is refused by the section reader (B-09).
VARIABLE = "MAG_SONDA_B15"
VALOR = "un-valor-de-texto-que-nadie-debe-ver"
OTRO = "otro-valor-de-texto"
ORIGEN = "http://127.0.0.1:5173"

TOKEN = "tok-de-la-sonda-b15"

#: What the child does: it types the commands, starts the server through the
#: private channel, and measures the handover. It answers one line, `RESULTADO
#: <json>`, with everything it saw -- stdout, stderr and the server's log
#: included, which is where "the value is never printed" is measured.
SONDA = (
    f"PLAZO_PROCESO_S = {PLAZO_PROCESO_S!r}\n"
    f"PLAZO_HOLGADO_S = {PLAZO_HOLGADO_S!r}\n"
    + r'''
import io, json, os, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, os.environ["PYTHONPATH"])
from multiagentg.infrastructure.agent_server import relevo
from multiagentg.presentation import cli

datos = Path(sys.argv[1])
puerto = int(sys.argv[2])
token_entrada = sys.argv[3]
estado = Path(sys.argv[4])
registro = Path(sys.argv[5])

VARIABLE = "MAG_SONDA_B15"
VALOR = "un-valor-de-texto-que-nadie-debe-ver"
OTRO = "otro-valor-de-texto"
ORIGEN = "http://127.0.0.1:5173"


def info():
    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:%d/api/server_info" % puerto, timeout=5
        ) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return {}


def esperar_arranque(plazo):
    inicio = time.monotonic()
    while time.monotonic() - inicio < plazo:
        if info():
            return True
        time.sleep(0.5)
    return False


def esperar_otro_arranque(anterior, plazo):
    """The same port answering with a DIFFERENT run id."""
    inicio = time.monotonic()
    while time.monotonic() - inicio < plazo:
        vivo = info()
        if vivo and vivo.get("arranque") and vivo.get("arranque") != anterior:
            return vivo
        time.sleep(0.5)
    return {}


def esperar_muerte(proceso, plazo):
    """Wait for graceful process teardown after the listener has closed."""
    inicio = time.monotonic()
    while proceso.poll() is None and time.monotonic() - inicio < plazo:
        time.sleep(0.25)
    return proceso.poll() is not None


def knob(*argumentos):
    """`mag server ...` como la escribe la persona, con su salida capturada."""
    salida, errores = io.StringIO(), io.StringIO()
    antes_out, antes_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = salida, errores
    try:
        codigo = cli.main(list(argumentos))
    finally:
        sys.stdout, sys.stderr = antes_out, antes_err
    return codigo, salida.getvalue(), errores.getvalue()


def matar(pid):
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    import signal

    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


medido = {"visto": {}, "impreso": {}}

# --- Sin servidor: el cambio se guarda y no hay nada que reiniciar ----------
medido["set_sin_servidor"] = knob(
    "server", "set", "env", VARIABLE, VALOR, "--state-dir", str(estado)
)
medido["fichero"] = (estado / "prefs.toml").read_text(encoding="utf-8")

# --- Un cambio que no cambia nada: no escribe y no reinicia -----------------
antes = (estado / "prefs.toml").read_bytes()
medido["set_valor_vacio"] = knob(
    "server", "set", "env", VARIABLE, "", "--state-dir", str(estado)
)
medido["unset_ausente"] = knob(
    "server", "unset", "env", "MAG_QUE_NO_ESTA", "--state-dir", str(estado)
)
medido["set_repetido"] = knob(
    "server", "set", "env", VARIABLE, VALOR, "--state-dir", str(estado)
)
medido["bytes_no_op"] = (estado / "prefs.toml").read_bytes() == antes

# --- El servidor, como lo arranca la ventana --------------------------------
salida = open(registro, "w", encoding="utf-8", errors="replace")
entorno = dict(os.environ)
entorno.pop("MAG_AUTH_TOKEN", None)
marco = 'mag-canal-v1 {"token":"%s"}\n' % token_entrada
proceso = subprocess.Popen(
    [sys.executable, "-m", "multiagentg.presentation.cli", "server",
     "--port", str(puerto), "--data-dir", str(estado)],
    stdin=subprocess.PIPE, stdout=salida, stderr=subprocess.STDOUT,
    env=entorno, cwd=str(datos),
)
proceso.stdin.write(marco.encode("utf-8"))
proceso.stdin.flush()
proceso.stdin.close()
try:
    # A server that never answers is one that is still starting or one that
    # left: its exit code and the end of its log say which.
    assert esperar_arranque(PLAZO_PROCESO_S), "el servidor no arranco: codigo %s\n%s" % (
        proceso.poll(),
        registro.read_text(encoding="utf-8", errors="replace")[-3000:],
    )
    primera = info()
    medido["pid_anterior"] = proceso.pid
    medido["arranque_anterior"] = primera.get("arranque")

    # --- Un cambio con el servidor vivo: muere el anterior, nace otro -------
    medido["set_env"] = knob(
        "server", "set", "env", VARIABLE, OTRO, "--state-dir", str(estado)
    )
    medido["segunda"] = esperar_otro_arranque(primera.get("arranque"), PLAZO_PROCESO_S)
    # Uvicorn closes the listener before finishing its graceful lifespan
    # shutdown: a new run id can answer while the old process is still exiting.
    # Wait for the actual death, with a bound; do not accept a survivor.
    medido["anterior_muerto"] = esperar_muerte(proceso, PLAZO_HOLGADO_S)
    registro_2 = json.loads((estado / "motor.json").read_text(encoding="utf-8"))
    medido["pid_nuevo"] = registro_2["pid"]
    medido["arranque_nuevo"] = registro_2["arranque"]

    # --- Quitarla: otro relevo, y el valor deja de estar en el fichero -------
    medido["unset_env"] = knob(
        "server", "unset", "env", VARIABLE, "--state-dir", str(estado)
    )
    medido["tercera"] = esperar_otro_arranque(
        medido["segunda"].get("arranque"), PLAZO_PROCESO_S
    )
    medido["fichero_sin_variable"] = (
        "MAG_SONDA_B15" not in (estado / "prefs.toml").read_text(encoding="utf-8")
    )

    # --- El hostname: se guarda, se reinicia, y el bind sigue siendo loopback
    medido["set_hostname"] = knob(
        "server", "set", "hostname", "localhost", "--state-dir", str(estado)
    )
    medido["cuarta"] = esperar_otro_arranque(medido["tercera"].get("arranque"), PLAZO_PROCESO_S)
    medido["get_hostname"] = knob("server", "get", "--state-dir", str(estado))

    # --- El CORS: el knob extra llega a la politica del servidor vivo -------
    medido["set_cors"] = knob(
        "server", "set", "cors", ORIGEN, "--state-dir", str(estado)
    )
    medido["quinta"] = esperar_otro_arranque(medido["cuarta"].get("arranque"), PLAZO_PROCESO_S)
    peticion = urllib.request.Request(
        "http://127.0.0.1:%d/api/server_info" % puerto,
        headers={"Origin": ORIGEN, "Host": "127.0.0.1:%d" % puerto},
    )
    try:
        with urllib.request.urlopen(peticion, timeout=PLAZO_HOLGADO_S) as r:
            medido["cors_permitido"] = r.headers.get("access-control-allow-origin")
    except urllib.error.HTTPError as e:
        medido["cors_permitido"] = e.headers.get("access-control-allow-origin")
    medido["registro_relevo"] = json.loads(
        (estado / "motor.json").read_text(encoding="utf-8")
    )
finally:
    # El reemplazo es un nieto de este proceso: se le para por su pid, que es
    # la que el registro de la última corrida nombra.
    try:
        registro_final = json.loads(
            (estado / "motor.json").read_text(encoding="utf-8")
        )
        matar(registro_final["pid"])
    except Exception:
        pass
    salida.close()
    if proceso.poll() is None:
        proceso.kill()
        proceso.wait(timeout=PLAZO_HOLGADO_S)

medido["registro_del_servidor"] = registro.read_text(encoding="utf-8", errors="replace")
print("RESULTADO " + json.dumps(medido, default=str))
'''
)


@pytest.fixture(scope="module")
def sonda(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """`mag server` de verdad y los knobs escritos contra ella."""
    base = tmp_path_factory.mktemp("sonda_b15")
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
    with pytest.MonkeyPatch.context() as mp:
        # P-131: `mag server` fixes OH_SECRET_KEY and OH_PERSISTENCE_DIR in the
        # environment of the process that runs it, both pointing at the state
        # folder it was told about (P-027, P-030). Declaring them here puts
        # monkeypatch on their side, so it restores on teardown whatever was
        # there before the probe; popping them after the run is what keeps this
        # process from leaving its own keys behind, which a later CLI would
        # inherit and spend on a cipher key of a folder that no longer exists.
        for nombre in ("OH_SECRET_KEY", "OH_PERSISTENCE_DIR"):
            if nombre in os.environ:
                mp.setenv(nombre, os.environ[nombre])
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
        for nombre in ("OH_SECRET_KEY", "OH_PERSISTENCE_DIR"):
            os.environ.pop(nombre, None)
    linea = [
        parte
        for parte in resultado.stdout.splitlines()
        if parte.startswith("RESULTADO ")
    ]
    assert linea, resultado.stdout + resultado.stderr
    visto = json.loads(linea[-1][len("RESULTADO ") :])
    visto["estado"] = estado
    visto["puerto"] = puerto
    return visto


# --- El registro de la corrida, sin servidor de por medio -------------------


def test_el_registro_se_lee_y_se_escribe_atomico(tmp_path):
    registro = relevo.escribir(tmp_path, 8123, "127.0.0.1")
    assert registro.pid == os.getpid()
    assert registro.port == 8123
    leido = relevo.leer(tmp_path)
    assert leido == registro
    assert solo_del_dueno(tmp_path / relevo.NOMBRE_DEL_FICHERO)


def test_el_registro_no_lleva_ninguna_credencial(tmp_path):
    relevo.escribir(tmp_path, 8124, "127.0.0.1")
    carga = json.loads(
        (tmp_path / relevo.NOMBRE_DEL_FICHERO).read_text(encoding="utf-8")
    )
    # El nonce es lo que deja pedir un reinicio, y no es una credencial: lo que
    # no está aquí es el token de sesión ni el de aprobación (P-075).
    assert sorted(carga) == ["arranque", "host", "nonce", "pid", "port", "version"]
    texto = json.dumps(carga)
    assert TOKEN not in texto
    assert "aprobacion" not in texto


def test_sin_registro_no_hay_nada_que_reiniciar(tmp_path):
    assert relevo.leer(tmp_path) is None
    (tmp_path / relevo.NOMBRE_DEL_FICHERO).write_text("{roto", encoding="utf-8")
    assert relevo.leer(tmp_path) is None


def test_un_relevo_sin_marca_espera_cero():
    assert relevo._puerto_del_relevo({}) is None
    assert relevo.esperar_relevo({}) is False
    assert relevo._puerto_del_relevo({relevo.MARCA: "no-es-un-puerto"}) is None


def test_la_ruta_exige_el_nonce_de_esta_corrida(tmp_path):
    from fastapi import FastAPI

    registro = relevo.escribir(tmp_path, 8125, "127.0.0.1")
    app = FastAPI()
    relevo.instalar_ruta(app, "token-x", "aprobacion-x", registro)
    cliente = TestClient(app)
    assert cliente.post(relevo.RUTA, json={"nonce": "otra"}).status_code == 400
    assert cliente.post(relevo.RUTA, json={}).status_code == 400


def test_sin_registro_no_hay_ruta_nueva(tmp_path):
    """Una app de test sigue siendo exactamente la de siempre (B-15)."""
    from fastapi import FastAPI

    app = FastAPI()
    relevo.instalar_ruta(app, "token-x", "aprobacion-x", None)
    assert TestClient(app).post(relevo.RUTA, json={}).status_code == 404


def test_el_registro_vive_donde_el_comando_lo_busca(tmp_path):
    """El registro y los knobs, en la MISMA carpeta de estado.

    `mag server set` sin `--state-dir` pide el reinicio en
    `relevo.escribir(doctor.default_state_dir(), ...)`, que es la misma carpeta
    de la que `entorno_servidor` lee y escribe `[server]`. `--data-dir` nombra
    OTRA cosa: la carpeta de datos de la corrida, donde el vendor persiste.
    Escribir el registro allí dejaría al servidor sin nadie que lo reinicie.
    """
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=tmp_path)
    registro = relevo.escribir(tmp_path, 8127, "127.0.0.1")

    assert relevo._ruta(None).parent == tmp_path
    assert relevo._ruta(None).name == relevo.NOMBRE_DEL_FICHERO
    assert relevo.leer(tmp_path) == registro
    assert relevo.leer(None) == registro
    # Lo que `mag server set` lee sin `--state-dir` es lo mismo que el servidor
    # escribió: una sola carpeta de estado para las dos mitades del reinicio.
    assert relevo.leer() == registro


def test_la_info_publica_la_identidad_de_esta_corrida(tmp_path):
    registro = relevo.escribir(tmp_path, 8126, "127.0.0.1")
    app = create_app(
        auth_token=TOKEN,
        conversations_path=tmp_path / "conversations",
        workspace_path=tmp_path / "workspace",
        registro_relevo=registro,
    )
    cliente = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    carga = cliente.get("/api/server_info").json()
    assert carga["arranque"] == registro.arranque
    assert carga["persistence"]


# --- El comando, sin servidor de por medio -----------------------------------


# --- The relay of the per-user service (spec 028) -----------------------------

INSTANCIA = "0e4e2f8e-5a0f-4a53-9b5e-3f1f6d1f0a11"


def _lanzado(monkeypatch: pytest.MonkeyPatch, registro: relevo.Registro):
    """The command and the options the relay of `registro` is launched with."""
    visto: list = []

    class Hijo:
        pid = 1

        def __init__(self, orden, **opciones) -> None:
            self.stdin = io.BytesIO()
            visto.extend([orden, opciones])

    monkeypatch.setattr(relevo.subprocess, "Popen", Hijo)
    relevo.lanzar_relevo(registro, "un-token", "una-aprobacion", entorno={"A": "1"})
    return visto


def test_el_registro_del_servicio_nombra_su_instancia_y_su_carpeta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    registro = relevo.escribir("relativa", 8123, "127.0.0.1", INSTANCIA)
    assert registro.instancia == INSTANCIA
    assert registro.carpeta == str((tmp_path / "relativa").resolve())
    assert relevo.leer("relativa") == registro


def test_el_relevo_del_servicio_conserva_su_instancia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registro = relevo.escribir(tmp_path, 8123, "127.0.0.1", INSTANCIA)
    orden, opciones = _lanzado(monkeypatch, registro)
    assert orden[-4:] == [
        "--data-dir",
        str(tmp_path.resolve()),
        "--daemon-instance",
        INSTANCIA,
    ]
    esperadas = relevo.detached_launch(
        {"A": "1", relevo.MARCA: "8123", "PYTHONSAFEPATH": "1"}
    )
    assert {clave: opciones[clave] for clave in esperadas} == esperadas
    assert Path(opciones["stdout"].name) == tmp_path.resolve() / "logs" / "service.log"
    assert "un-token" not in str(orden) + str(opciones)


def test_el_relevo_se_anuncia_antes_de_tener_las_credenciales(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A028-security-02: a replacement nobody announced came back after `stop`.
    One that cannot be announced does not take over."""
    muertes: list[int] = []

    class Hijo:
        pid = 31

        def __init__(self, *_orden, **_opciones) -> None:
            self.stdin = io.BytesIO()

        def kill(self) -> None:
            muertes.append(self.pid)

    def anunciar(pid: int) -> None:
        raise OSError(f"no space left to announce {pid}")

    monkeypatch.setattr(relevo.subprocess, "Popen", Hijo)
    registro = relevo.escribir(tmp_path, 8123, "127.0.0.1", INSTANCIA)
    monkeypatch.setattr(relevo, "_ANUNCIAR", [anunciar])
    with pytest.raises(OSError, match="announce 31"):
        relevo.lanzar_relevo(registro, "un-token", "una-aprobacion", entorno={})
    assert muertes == [31]


def test_el_relevo_de_un_servidor_en_primer_plano_no_cambia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registro = relevo.escribir(tmp_path, 8123, "127.0.0.1")
    assert set(json.loads((tmp_path / "motor.json").read_text(encoding="utf-8"))) == {
        "version",
        "pid",
        "port",
        "host",
        "nonce",
        "arranque",
    }
    orden, opciones = _lanzado(monkeypatch, registro)
    assert orden[3:] == ["server", "--port", "8123", "--host", "127.0.0.1"]
    # A028-security-05: it is launched from the state folder, and what is in
    # that folder is not a place to import from.
    assert opciones["env"] == {"A": "1", relevo.MARCA: "8123", "PYTHONSAFEPATH": "1"}
    assert opciones["stdout"] is subprocess.DEVNULL
    assert opciones.get("creationflags", 0) == getattr(
        subprocess, "CREATE_NO_WINDOW", 0
    )
    assert "start_new_session" not in opciones


def test_quien_se_va_no_espera_mas_que_su_reemplazo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The replacement needs the lock of its predecessor: an open stream must not
    keep it longer than the replacement waits."""

    class Servidor:
        should_exit = False
        config = SimpleNamespace(timeout_graceful_shutdown=None)

    servidor = Servidor()
    monkeypatch.setattr(relevo, "_SERVIDOR", [servidor])
    relevo.solicitar_salida()
    assert servidor.should_exit is True
    assert servidor.config.timeout_graceful_shutdown == relevo.DRENAJE_S
    # The whole exit fits in the wait of whoever comes next.
    assert relevo.DRENAJE_S < relevo.SALIDA_S < relevo.ESPERA_S
    assert relevo.ESPERA_ARRANQUE_S > relevo.ESPERA_S


#: A server that has finished and whose process has a thread that never will: the
#: one that waits for a model. `run` waits for it, as asyncio does.
TERCO = """
import asyncio, sys, threading, time
from multiagentg.infrastructure.agent_server import relevo


class Servidor:
    should_exit = False

    async def serve(self, sockets=None):
        print("sirve", flush=True)
        while not self.should_exit:
            await asyncio.sleep(0.01)
        print("cerrado", flush=True)

    def run(self):
        async def todo():
            asyncio.get_running_loop().run_in_executor(None, threading.Event().wait)
            await self.serve()

        asyncio.run(todo())


relevo.REMATE_S = 0.2
servidor = Servidor()
relevo.instalar_servidor(servidor)
if sys.argv[1] == "pedido":
    threading.Timer(0.2, relevo.solicitar_salida).start()
else:
    servidor.should_exit = True
relevo.servir(servidor, dedicado=sys.argv[1] == "dedicado")
"""


@pytest.mark.parametrize("como", ["pedido", "dedicado", "a-mano"])
def test_un_servidor_cerrado_no_sigue_siendo_un_proceso(como: str) -> None:
    """A028-behaviour-01: the process that waited for a model kept the lock of
    the folder, and its replacement gave up and left nobody serving."""
    hecho = subprocess.run(
        [sys.executable, "-c", TERCO, como],
        env=os.environ | {"PYTHONPATH": str(RAIZ / "src")},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    assert hecho.returncode == 0, hecho.stderr
    assert hecho.stdout.split() == ["sirve", "cerrado"]
    assert "its process is ended" in hecho.stderr


def test_un_servidor_que_termina_bien_no_se_lleva_el_proceso() -> None:
    """Whoever runs the server inside a longer program goes on with it."""
    codigo = TERCO.replace("threading.Event().wait", "time.sleep, 0") + (
        "time.sleep(1)\nprint('sigue', flush=True)\nsys.exit(3)\n"
    )
    hecho = subprocess.run(
        [sys.executable, "-c", codigo, "a-mano"],
        env=os.environ | {"PYTHONPATH": str(RAIZ / "src")},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    assert hecho.returncode == 3, hecho.stderr
    assert hecho.stdout.split() == ["sirve", "cerrado", "sigue"]


@pytest.fixture
def estado(tmp_path, monkeypatch) -> Path:
    """A state folder of this test, and nothing else: `MULTIAGENTG_HOME`."""
    carpeta = tmp_path / "estado"
    carpeta.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(carpeta))
    return carpeta


def test_la_carpeta_de_estado_se_acepta_en_las_dos_posiciones(
    estado: Path, capsys
) -> None:
    """Donde la persona la escribe: antes del knob y después del valor.

    argparse reparte las opciones hasta que entra en el subparser del knob, así
    que sólo la segunda posición funciona si no se declara allí también (B-15).
    """
    for argumentos in (
        ["server", "set", "--state-dir", str(estado), "env", VARIABLE, VALOR],
        ["server", "set", "env", VARIABLE, VALOR, "--state-dir", str(estado)],
    ):
        assert cli.main(argumentos) == 0
    assert len((estado / "prefs.toml").read_text(encoding="utf-8").splitlines()) >= 1


def test_el_comando_nunca_imprime_el_valor(estado: Path, capsys) -> None:
    assert cli.main(["server", "set", "env", VARIABLE, VALOR]) == 0
    assert cli.main(["server", "unset", "env", VARIABLE]) == 0
    salida = capsys.readouterr()
    for linea in salida.out.splitlines() + salida.err.splitlines():
        assert VALOR not in linea


def test_la_variable_vacia_es_un_no_op(estado: Path, capsys) -> None:
    assert cli.main(["server", "set", "env", VARIABLE, VALOR]) == 0
    con_variable = (estado / "prefs.toml").read_bytes()
    capsys.readouterr()
    assert cli.main(["server", "set", "env", VARIABLE, "  "]) == 0
    assert (estado / "prefs.toml").read_bytes() == con_variable
    assert capsys.readouterr().out.startswith("sin cambio")


def test_un_no_op_dice_que_no_cambia(estado: Path, capsys) -> None:
    capsys.readouterr()
    assert cli.main(["server", "unset", "env", "MAG_QUE_NO_ESTA"]) == 0
    assert "sin cambio" in capsys.readouterr().out
    assert cli.main(["server", "set", "env", VARIABLE, VALOR]) == 0
    capsys.readouterr()
    # El mismo valor otra vez: no escribe y no reinicia.
    assert cli.main(["server", "set", "env", VARIABLE, VALOR]) == 0
    assert capsys.readouterr().out.startswith("sin cambio")


def test_un_set_sin_nombrar_nada_es_un_no_op(estado: Path, capsys) -> None:
    """La fila del no-op: sin variable, o con una vacía, nada se escribe.

    Sin argumento obligatorio: argparse saldría con código 2 y un Usage, que es
    un error, y la fila pide lo contrario.
    """
    for argumentos in (
        ["server", "set", "env"],
        ["server", "set", "env", VARIABLE],
        ["server", "set", "hostname"],
        ["server", "set", "cors"],
    ):
        assert cli.main(argumentos) == 0, argumentos
        assert capsys.readouterr().out.startswith("sin cambio")
    assert not (estado / "prefs.toml").exists()


def test_el_comando_rechaza_lo_que_no_admite(estado: Path, capsys) -> None:
    capsys.readouterr()
    assert cli.main(["server", "set", "hostname", "0.0.0.0"]) == 1
    assert "Error:" in capsys.readouterr().out
    capsys.readouterr()
    assert cli.main(["server", "get"]) == 0
    assert "(nada guardado)" in capsys.readouterr().out


# --- Las filas del informe, contra el servidor de verdad --------------------


def test_el_valor_queda_en_el_fichero_que_senala_el_producto(sonda: dict) -> None:
    assert VARIABLE in sonda["fichero"]
    assert VALOR in sonda["fichero"]
    assert "[server.env]" in sonda["fichero"]


def test_el_valor_no_se_imprime_en_ninguna_salida(sonda: dict) -> None:
    for nombre, valor in sonda.items():
        if nombre in ("fichero", "estado", "puerto", "registro_del_servidor"):
            continue
        texto = json.dumps(valor, default=str) if not isinstance(valor, str) else valor
        assert VALOR not in texto, nombre
        assert OTRO not in texto, nombre
        assert TOKEN not in texto, nombre
    # El registro del proceso, que es stdout y stderr del servidor juntos.
    assert VALOR not in sonda["registro_del_servidor"]
    assert OTRO not in sonda["registro_del_servidor"]


def test_un_cambio_sin_servidor_no_reinicia_nada(sonda: dict) -> None:
    codigo, salida, _ = sonda["set_sin_servidor"]
    assert codigo == 0
    assert "no había servidor corriendo" in salida


def test_un_no_op_no_escribe_ni_reinicia(sonda: dict) -> None:
    assert sonda["bytes_no_op"], "un no-op escribió el fichero"
    for fila in ("set_valor_vacio", "unset_ausente", "set_repetido"):
        codigo, salida, _ = sonda[fila]
        assert codigo == 0, fila
        assert salida.startswith("sin cambio"), (fila, salida)


def test_el_cambio_reinicia_el_servidor_que_corria(sonda: dict) -> None:
    assert sonda["segunda"].get("arranque"), "el puerto no volvió a responder"
    assert sonda["arranque_nuevo"] == sonda["segunda"]["arranque"]
    assert sonda["arranque_nuevo"] != sonda["arranque_anterior"]
    # El proceso anterior murió y el que responde es otro.
    assert sonda["anterior_muerto"], "el proceso anterior sigue vivo"
    assert sonda["pid_nuevo"] != sonda["pid_anterior"]


def test_quitar_la_variable_es_otro_relevo(sonda: dict) -> None:
    assert sonda["fichero_sin_variable"]
    assert sonda["tercera"].get("arranque") not in ("", None)
    assert sonda["tercera"]["arranque"] != sonda["segunda"]["arranque"]
    codigo, salida, _ = sonda["unset_env"]
    assert codigo == 0 and "borrada" in salida


def test_el_hostname_se_guarda_y_reinicia(sonda: dict) -> None:
    assert sonda["cuarta"].get("arranque")
    codigo, salida, _ = sonda["set_hostname"]
    assert codigo == 0 and "guardado" in salida
    _, get_salida, _ = sonda["get_hostname"]
    assert "hostname: localhost" in get_salida
    assert VALOR not in get_salida and OTRO not in get_salida


def test_el_knob_cors_llega_al_servidor_vivo(sonda: dict) -> None:
    assert sonda["quinta"].get("arranque")
    assert sonda["cors_permitido"] == ORIGEN


def test_el_registro_que_queda_es_de_la_ultima_corrida(sonda: dict) -> None:
    assert sonda["registro_relevo"]["arranque"] == sonda["quinta"]["arranque"]
    assert TOKEN not in json.dumps(sonda["registro_relevo"])
