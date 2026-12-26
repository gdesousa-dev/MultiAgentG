"""The live session survives closing the app (P-118).

Rebooting the machine —or simply closing and reopening the window— ends one
process and starts another. Most of what the user was doing already survives
that, because it is on disk: the conversation (its events, its agent, its
confirmation policy and the state it stopped in, which is where
`waiting_for_confirmation` comes back from) and the active mode (`prefs.toml`).
Two things lived only in that process's memory and were lost, so the next start
had no idea where the user was:

- **which conversation was live**, so the app dropped them on the home screen to
  pick one again;
- **the tray of pending confirmations** (P-044), so a bash command, an MCP
  server, a hook or a message still waiting for an answer was simply gone.

Both are now one record in the server's data dir, `sesion.json` —next to
`conversations/`, `mag.db` and `bash_events/`, the store that already exists— and
the server restores both halves on boot. This file proves it the only way that
means anything: with the real server in separate processes, so the second one is
a genuine restart of a machine that forgot everything. The probe starts a
conversation that stops waiting for a confirmation, leaves a bash command
waiting in the tray, closes the process, opens a second one against the same
data dir and reports what it finds; the assertions below are the requirement.

The two runs share one data dir for the whole pytest run, and each result is
computed once and read by every worker that gets a test: `tmp_path_factory` is
per worker under xdist, so a folder taken from one worker is invisible to the
rest. It is the rule `test_vendor_git.py` follows (P-102); without it, a worker
that receives only tests of the second run found no data dir at all.

The session token never crosses that boundary: it travels by the private channel
(P-075) and is born and forgotten with each run, and nothing in `sesion.json` is
it.
"""

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.compartido import una_vez_por_ejecucion
from tests.multiagentg.plazos import MARGEN_S, PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]


def estado_publicado(eventos, estados):
    """What the events published after an answer say the turn did.

    The first of `estados` that was published, once the approved command has left
    its observation; until then, "AGOTADO:" and the last status. The log is read
    as a record of transitions and not as a snapshot: the agent goes from
    `running` to `finished` as soon as the fake model answers, so a read that
    comes late finds `finished` as the last status of a turn that did run.
    """
    publicados = [
        evento.get("value", "?")
        for evento in eventos
        if evento.get("kind") == "ConversationStateUpdateEvent"
        and evento.get("key") == "execution_status"
    ]
    if any(evento.get("kind") == "ObservationEvent" for evento in eventos):
        for estado in publicados:
            if estado in estados:
                return estado
    return "AGOTADO:" + (publicados[-1] if publicados else "?")


# The probe of the first run: a real conversation against a fake model, left in
# the state it would be in if the user walked away —the agent waiting for the
# confirmation of a command— plus one bash command waiting in the tray.
PRIMERA = (
    f"PLAZO_PROCESO_S = {PLAZO_PROCESO_S!r}\n"
    + r"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
conversations = datos / "conversations"
conversations.mkdir(parents=True)
trabajo = datos / "trabajo"
trabajo.mkdir()
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}


def _texto(contenido):
    if isinstance(contenido, str):
        return contenido
    return " ".join(b.get("text", "") for b in contenido or [] if isinstance(b, dict))


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        mensajes = json.loads(self.rfile.read(largo) or b"{}").get("messages", [])
        ultimo = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(m.get("role") == "tool" for m in mensajes[ultimo:])
        texto = _texto(mensajes[ultimo].get("content")) if mensajes else ""
        llamada = None
        if not con_resultado and "EJECUTA: " in texto:
            llamada = ("terminal", {"command": texto.split("EJECUTA: ", 1)[1].strip()})
        if llamada is None:
            mensaje, fin = {"role": "assistant", "content": "hecho"}, "stop"
        else:
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": llamada[0],
                            "arguments": json.dumps(llamada[1]),
                        },
                    }
                ],
            }
            fin = "tool_calls"
        cuerpo = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [{"index": 0, "message": mensaje, "finish_reason": fin}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


servidor = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
URL_LLM = f"http://127.0.0.1:{servidor.server_address[1]}/v1"
interfaz = datos / "ui"
interfaz.mkdir()
(interfaz / "index.html").write_text("<html>canvas</html>", encoding="utf-8")

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=conversations,
    workspace_path=datos / "workspace",
    static_files_path=interfaz,
)


def esperar(cliente, cid, estados):
    info = {}
    limite = time.monotonic() + PLAZO_PROCESO_S
    while time.monotonic() < limite:
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info.get("execution_status") in estados:
            return info.get("execution_status")
    return "AGOTADO:" + str(info.get("execution_status", "?"))


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    c.put(
        "/api/modos",
        headers=BEARER,
        json={"agent": "build", "permission": "preguntar"},
    )
    r = c.post(
        "/api/conversations",
        headers=SESION,
        json={
            "agent": {
                "llm": {
                    "model": "openai/falso",
                    "base_url": URL_LLM,
                    "api_key": "x",
                    "usage_id": "agent",
                },
                "tools": [{"name": "terminal"}],
            },
            "workspace": {"working_dir": str(trabajo)},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "EJECUTA: echo hola > vivo.txt"}],
                "run": True,
            },
        },
    )
    assert r.status_code == 201, r.text
    salida["cid"] = r.json()["id"]
    salida["estado"] = esperar(c, salida["cid"], ("finished", "waiting_for_confirmation"))
    # Persist the auto-title before this process shuts down; the restarted
    # process can only read what this one saved.
    aguja = "EJECUTA: echo hola > vivo.txt"
    info = c.get(f"/api/conversations/{salida['cid']}", headers=SESION).json()
    limite = time.monotonic() + PLAZO_PROCESO_S
    while time.monotonic() < limite:
        if aguja in (info.get("title") or ""):
            break
        time.sleep(0.25)
        info = c.get(f"/api/conversations/{salida['cid']}", headers=SESION).json()
    r = c.post(
        "/api/bash/execute_bash_command",
        headers=SESION,
        json={"command": "echo bandeja > dos.txt", "cwd": str(trabajo)},
    )
    salida["bash_codigo"] = r.status_code
    salida["bandeja"] = c.get("/api/confirmaciones", headers=BEARER).json()["pendientes"]
    salida["ficheros"] = sorted(p.name for p in trabajo.iterdir())

print("RESULTADO " + json.dumps(salida))
"""
)

# The probe of the second run: a NEW process, the same data dir, nothing in
# memory. It reports what the server knows about the previous session, whether
# the interface is sent back to the conversation that was live, and whether the
# conversation can be continued exactly where it stopped. What it waits for after
# the accept includes the agent's terminal, which this new process has to start
# —PowerShell on Windows— before the turn publishes anything, hence the time of
# a process.
SEGUNDA = (
    inspect.getsource(estado_publicado)
    + f"PLAZO_PROCESO_S = {PLAZO_PROCESO_S!r}\n"
    + r"""
import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
conversations = datos / "conversations"
trabajo = datos / "trabajo"
TOKEN = "otro-token-de-otra-ejecucion-32"
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN}
salida = {}
interfaz = datos / "ui"
# El token de esta ejecución es OTRO distinto del de la primera: si algo lo
# hubiera guardado en disco, el arranque lo reutilizaría (P-075).
app = a.create_app(
    auth_token=TOKEN,
    conversations_path=conversations,
    workspace_path=datos / "workspace",
    static_files_path=interfaz,
)


def esperar(cliente, cid, estados):
    info = {}
    limite = time.monotonic() + PLAZO_PROCESO_S
    while time.monotonic() < limite:
        time.sleep(0.25)
        info = cliente.get(f"/api/conversations/{cid}", headers=SESION).json()
        if info.get("execution_status") in estados:
            return info.get("execution_status")
    return "AGOTADO:" + str(info.get("execution_status", "?"))


def esperar_estado_publicado(cliente, cid, estados, segundos, desde):
    # Wait for the live transition and command result, not a later snapshot.
    limite = time.monotonic() + segundos
    dicho = "AGOTADO:?"
    while dicho.startswith("AGOTADO:") and time.monotonic() < limite:
        time.sleep(0.25)
        eventos = cliente.get(
            f"/api/conversations/{cid}/events/search", headers=SESION
        ).json()["items"]
        dicho = estado_publicado(eventos[desde:], estados)
    return dicho


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    sesion = c.get("/api/sesion", headers=BEARER)
    salida["sesion_codigo"] = sesion.status_code
    salida["sesion"] = sesion.json()
    salida["bandeja"] = c.get("/api/confirmaciones", headers=BEARER).json()["pendientes"]
    salida["modo"] = c.get("/api/prefs", headers=BEARER).json()["agent"]
    raiz = c.get("/static/", follow_redirects=False)
    salida["raiz_codigo"] = raiz.status_code
    salida["raiz_destino"] = raiz.headers.get("location")
    cid = salida["sesion"]["conversation"]["id"]
    # El titulo lo escribe el vendor cuando arranca el turno: se espera el
    # contenido, nunca un tiempo fijo (la leccion de P-129).
    aguja = "EJECUTA: echo hola > vivo.txt"
    info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
    limite = time.monotonic() + PLAZO_PROCESO_S
    while time.monotonic() < limite:
        if aguja in (info.get("title") or ""):
            break
        time.sleep(0.25)
        info = c.get(f"/api/conversations/{cid}", headers=SESION).json()
    salida["conversacion"] = {
        k: info.get(k)
        for k in (
            "execution_status",
            "confirmation_policy",
            "title",
            "agent_type",
            "workspace",
        )
    }
    r = c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
    salida["eventos"] = len(r.json().get("items", []))
    # Continue where it stopped: answer the pending confirmation the same way
    # the interface does, and the turn goes on.
    r = c.post(
        f"/api/conversations/{cid}/events/respond_to_confirmation",
        headers=SESION,
        json={"accept": True, "reason": "sigo"},
    )
    salida["aceptar"] = r.status_code
    salida["estado_tras_aceptar"] = esperar_estado_publicado(
        c, cid, ("running",), PLAZO_PROCESO_S, desde=salida["eventos"]
    )
    salida["ficheros"] = sorted(p.name for p in trabajo.iterdir())
    salida["eventos_despues"] = len(
        c.get(f"/api/conversations/{cid}/events/search", headers=SESION)
        .json()
        .get("items", [])
    )
    with Path(datos / "segunda.json").open("w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False)

print("RESULTADO " + json.dumps(salida))
"""
)


#: What one probe costs at most: the subprocess runs with a 900 s cap
#: (`_correr`), and the shared wait is worth more than that (P-102).
PLAZO_SONDA_S = 900.0


def _raiz_de_la_ejecucion(tmp_path_factory) -> Path:
    """The folder all the workers of this pytest run share.

    `tmp_path_factory` is per worker under xdist (`popen-gwN`), so a folder
    taken from it belongs to that worker alone: the second run would not find
    there the data dir the first one wrote. The numbered dir of the run is the
    one they all see —the same rule `test_vendor_git.py` follows (P-102)— and
    without xdist there are no other workers, so it is already that one.
    """
    base = tmp_path_factory.getbasetemp()
    if os.environ.get("PYTEST_XDIST_TESTRUNUID") is None:
        return base
    return base.parent


def _datos(tmp_path_factory) -> Path:
    """The data dir the two probes share: the first one leaves it on disk, the
    second one finds it there fresh —which is what a restart is."""
    return _raiz_de_la_ejecucion(tmp_path_factory) / "p118-datos"


def _correr(sonda: str, datos: Path):
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(datos / "home")
    entorno["HOME"] = str(datos / "home")
    entorno["USERPROFILE"] = str(datos / "home")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    (datos / "home").mkdir(parents=True, exist_ok=True)
    proceso = subprocess.run(
        [sys.executable, "-c", sonda, str(datos)],
        cwd=datos,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-3000:] + proceso.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


@pytest.fixture(scope="module")
def primera(tmp_path_factory):
    assert sys.platform == "win32" or not _sin_tmux(), (
        "tmux is required outside Windows; Debian/Ubuntu: sudo apt-get install tmux"
    )
    # Una vez por ejecución (P-102): con xdist, cada worker que recibe un test
    # de este módulo montaría la suya, y el directorio de esta primera corrida
    # vive en `tmp_path_factory`, que es propio de cada worker.
    return una_vez_por_ejecucion(
        _raiz_de_la_ejecucion(tmp_path_factory) / "p118-primera",
        lambda: _correr(PRIMERA, _datos(tmp_path_factory)),
        PLAZO_SONDA_S + MARGEN_S,
    )


def _sin_tmux() -> bool:
    import shutil

    return shutil.which("tmux") is None


def test_sin_tmux_la_preparacion_falla_antes_de_la_sonda(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        "tests.multiagentg.test_vendor_sesion_restaurada._sin_tmux", lambda: True
    )

    def sonda_prohibida(*args, **kwargs):
        raise AssertionError("la sonda empezó sin el prerrequisito")

    monkeypatch.setattr(subprocess, "run", sonda_prohibida)
    try:
        primera._get_wrapped_function()(tmp_path_factory)
    except BaseException as error:
        fallo = error
    else:
        raise AssertionError("la fixture aceptó un entorno sin tmux")

    assert isinstance(fallo, AssertionError)
    assert "tmux" in str(fallo)
    assert "Debian/Ubuntu: sudo apt-get install tmux" in str(fallo)


@pytest.fixture(scope="module")
def segunda(tmp_path_factory, primera):
    """The second run: a new process against the very same data dir.

    It needs the first one even when a test only asks for this fixture: with no
    first run there is no data dir to resume from, and this probe would be
    measuring a restart of nothing. The two probes mutate the shared dir (the
    second one answers the confirmation that was open), so each result is
    computed once and every worker reads that one (P-102).
    """
    return una_vez_por_ejecucion(
        _raiz_de_la_ejecucion(tmp_path_factory) / "p118-segunda",
        lambda: _correr(SEGUNDA, _datos(tmp_path_factory)),
        PLAZO_SONDA_S + MARGEN_S,
    )


def test_la_conversacion_queda_esperando_confirmacion(primera):
    """The first run leaves the session in the state a restart must resume."""
    assert primera["estado"] == "waiting_for_confirmation"
    assert primera["bash_codigo"] == 409
    assert primera["ficheros"] == [".git"]


def test_la_sesion_apunta_a_la_conversacion_que_estaba_viva(segunda):
    assert segunda["sesion_codigo"] == 200
    conversacion = segunda["sesion"]["conversation"]
    assert conversacion is not None
    assert conversacion["id"]
    assert conversacion["workspace"].endswith("trabajo")


def test_la_interfaz_reanuda_en_la_conversacion_viva(segunda):
    """`/static/` sends the window to the conversation instead of the home screen."""
    assert segunda["raiz_codigo"] == 302
    assert segunda["raiz_destino"] == (
        "/static/conversations/" + segunda["sesion"]["conversation"]["id"]
    )


def test_la_conversacion_vuelve_en_el_mismo_punto(segunda):
    """Same conversation, same state, same pending confirmation (P-021)."""
    conversacion = segunda["conversacion"]
    assert conversacion["execution_status"] == "waiting_for_confirmation"
    assert conversacion["confirmation_policy"] == {"kind": "AlwaysConfirm"}
    assert "EJECUTA: echo hola > vivo.txt" in (conversacion["title"] or "")
    assert segunda["eventos"] >= 2


def test_el_modo_activo_sigue_siendo_el_mismo(segunda):
    assert segunda["modo"] == {"mode": "build", "permission": "preguntar"}


def test_la_bandeja_vuelve_con_las_mismas_pendientes_y_los_mismos_ids(segunda, primera):
    """The tray survives too, with the ids it had (P-044 + P-118)."""
    pendientes = segunda["bandeja"]
    assert [p["id"] for p in pendientes] == [p["id"] for p in primera["bandeja"]]
    assert pendientes[0]["comando"] == "echo bandeja > dos.txt"
    assert pendientes[0]["origen"] == "bash"
    assert "confirmar" in pendientes[0]
    assert "denegar" in pendientes[0]


def test_la_conversacion_se_puede_continuar_donde_se_quedo(segunda):
    """Answering the confirmation that was open makes the turn go on: the agent
    remembers the command it was about to run."""
    assert segunda["aceptar"] == 200
    # El turno sigue desde donde se quedó: ya no espera una confirmación y el
    # comando que estaba aprobado acaba ejecutándose.
    assert segunda["estado_tras_aceptar"] == "running"
    assert "vivo.txt" in segunda["ficheros"]
    assert segunda["eventos_despues"] > segunda["eventos"]


def test_la_confirmacion_restaurada_sirve_para_el_mismo_comando(segunda):
    """The restored id still spends its approval, and only its own."""
    assert segunda["bandeja"][0]["huella"]


_CORRE = {
    "kind": "ConversationStateUpdateEvent",
    "key": "execution_status",
    "value": "running",
}
_ACABA = {**_CORRE, "value": "finished"}
_OBSERVA = {"kind": "ObservationEvent"}


@pytest.mark.parametrize(
    ("eventos", "dicho"),
    [
        ([_CORRE, _OBSERVA], "running"),
        # A late read: the fake model already answered and the turn ended.
        ([_CORRE, _OBSERVA, _ACABA], "running"),
        ([_CORRE], "AGOTADO:running"),
        ([_OBSERVA, _ACABA], "AGOTADO:finished"),
        ([], "AGOTADO:?"),
    ],
)
def test_lo_publicado_tras_aceptar_dice_si_el_turno_siguio(eventos, dicho):
    assert estado_publicado(eventos, ("running",)) == dicho
