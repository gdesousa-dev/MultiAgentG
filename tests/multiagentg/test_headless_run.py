"""`mag run`: la corrida headless corre el bucle real del agente (P-111).

Se prueba de extremo a extremo con el vendor y un modelo falso (un servidor
HTTP compatible con OpenAI que pide ejecutar `ls` con la herramienta
`terminal` y, cuando ve el resultado, contesta «hecho»), igual que hace
`test_vendor_conversacion.py` con las conversaciones del servidor. Lo único
falso es quién contesta: el bucle, la puerta de ejecución y la terminal son los
de verdad.

Tres corridas, cada una en su proceso (el vendor se importa una vez y sus
singletons son globales, como en el servidor):

- **finish**: la corrida acaba `finished`, la salida legible por máquina lo
  dice, y el listado del repo llegó al modelo por una observación de la
  herramienta `terminal`: el bucle corrió y la puerta dejó pasar el comando.
- **blocked**: con el modo `preguntar` la puerta pide confirmación, y en una
  corrida sin nadie delante la deniega con el motivo de la política de
  corridas: la observación que ve el agente es el rechazo, no el listado.
- **sin prompt**: sin palabras en argv y con la entrada estándar vacía, la
  orden acaba con error en vez de quedarse esperando.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

RAIZ = Path(__file__).resolve().parents[2]

<<<<<<< HEAD
CASOS = ("finish", "blocked", "sin_prompt", "plan", "resume", "effort")
=======
CASOS = ("finish", "blocked", "sin_prompt", "plan", "resume", "stream")
>>>>>>> origin/main

SONDA = r"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from multiagentg.presentation import cli

datos = Path(sys.argv[1])
caso = sys.argv[2]
trabajo = datos / "repo"
(trabajo / "src").mkdir(parents=True)
(trabajo / "src" / "main.py").write_text("print('hola')\n", encoding="utf-8")
estado = datos / "estado"
estado.mkdir(parents=True)


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        cuerpo = json.loads(self.rfile.read(largo) or b"{}")
        with open(datos / "llamadas.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(cuerpo, ensure_ascii=False) + "\n")
        mensajes = cuerpo.get("messages", [])
        ultimo_usuario = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(
            m.get("role") == "tool" for m in mensajes[ultimo_usuario:]
        )
        if not con_resultado:
            mensaje = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "terminal",
                            "arguments": json.dumps({"command": "ls"}),
                        },
                    }
                ],
            }
            fin = "tool_calls"
        else:
            mensaje = {"role": "assistant", "content": "hecho"}
            fin = "stop"
        respuesta = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "falso",
                "choices": [
                    {"index": 0, "message": mensaje, "finish_reason": fin}
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(respuesta)))
        self.end_headers()
        self.wfile.write(respuesta)


servidor = ThreadingHTTPServer(("127.0.0.1", 0), Falso)
servidor.daemon_threads = True
threading.Thread(target=servidor.serve_forever, daemon=True).start()
(estado / "brains.toml").write_text(
    'default_profile = "falso"\n'
    "[[profiles]]\n"
    'name = "falso"\n'
    'kind = "openai_compatible"\n'
    f'base_url = "http://127.0.0.1:{servidor.server_address[1]}/v1"\n'
    'model = "modelo-falso"\n'
    'band = "A"\n'
    'api_key_env = ""\n',
    encoding="utf-8",
)

argv = ["run", "--state-dir", str(estado), "--repo", str(trabajo)]
if caso == "plan":
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "plan"\npermission = "automatico"\n', encoding="utf-8"
    )
if caso == "blocked":
    argv += ["--permission", "preguntar", "--json"]
else:
    argv += ["--json"]
<<<<<<< HEAD
if caso == "effort":
    argv += ["--effort", "high"]
=======
if caso == "stream":
    argv += ["--events"]
>>>>>>> origin/main
if caso != "sin_prompt":
    argv += ["lista", "src/"]
eventos_stream = []
primero = None
segundo = {}
if caso == "resume":
    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()) as buffer:
        codigo = cli.main(argv)
    primero = json.loads(buffer.getvalue())
    with contextlib.redirect_stdout(io.StringIO()) as buffer:
        codigo = cli.main(
            [
                "run",
                "--state-dir",
                str(estado),
                "--repo",
                str(trabajo),
                "--json",
                "--resume",
                primero["conversation_id"],
                "otra",
                "vez",
            ]
        )
    segundo = json.loads(buffer.getvalue())
elif caso == "stream":
    import contextlib
    import io

    captura_err = io.StringIO()
    with contextlib.redirect_stderr(captura_err):
        codigo = cli.main(argv)
    eventos_stream = [
        linea for linea in captura_err.getvalue().splitlines() if '"kind"' in linea
    ]
else:
    codigo = cli.main(argv)

tool_text = ""
system = ""
llamadas = []
if (datos / "llamadas.jsonl").exists():
    llamadas = [
        json.loads(line)
        for line in (datos / "llamadas.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    system = json.dumps(llamadas[0]["messages"][0]) if llamadas else ""
    for mensaje in reversed(llamadas[-1].get("messages", []) if llamadas else []):
        if mensaje.get("role") == "tool":
            contenido = mensaje.get("content")
            tool_text = (
                " ".join(
                    b.get("text", "")
                    for b in contenido
                    if isinstance(b, dict)
                )
                if isinstance(contenido, list)
                else str(contenido)
            )
            break

plan = "Create or update a plan file under the " + (
    Path(os.path.realpath(estado)).as_posix() + "/plan directory"
)


def _ultimo_usuario(llamadas):
    if not llamadas:
        return []
    return [
        m.get("content")
        for m in llamadas[-1].get("messages", [])
        if m.get("role") == "user"
    ]


print(
    "RESULTADO "
    + json.dumps(
        {
            "rc": codigo,
            "tool_text": tool_text[:400],
            "plans": system.count(plan),
            "eventos_stream": len(eventos_stream),
            "primero": primero,
            "segundo": segundo,
            "esfuerzo": [
                llamada.get("reasoning_effort")
                for llamada in llamadas
                if llamada.get("reasoning_effort")
            ],
            "usuario_ultimo": _ultimo_usuario(llamadas),
        }
    )
)
"""


def _ejecutar_escenario(caso, tmp_path_factory):
    assert sys.platform == "win32" or shutil.which("tmux") is not None, (
        "tmux is required outside Windows; Debian/Ubuntu: sudo apt-get install tmux"
    )
    tmp = tmp_path_factory.mktemp(f"headless-{caso}")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(tmp / "estado")
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp), caso],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        stdin=subprocess.DEVNULL,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-3000:]
    datos = json.loads(lineas[-1][len("RESULTADO ") :])
    return caso, proceso, datos


@pytest.fixture(scope="module")
def salida_finish(tmp_path_factory):
    return _ejecutar_escenario("finish", tmp_path_factory)


@pytest.fixture(scope="module")
def salida_blocked(tmp_path_factory):
    return _ejecutar_escenario("blocked", tmp_path_factory)


@pytest.fixture(scope="module")
def salida_sin_prompt(tmp_path_factory):
    return _ejecutar_escenario("sin_prompt", tmp_path_factory)


@pytest.fixture(scope="module")
def salida_plan(tmp_path_factory):
    return _ejecutar_escenario("plan", tmp_path_factory)


@pytest.fixture(scope="module")
def salida_stream(tmp_path_factory):
    return _ejecutar_escenario("stream", tmp_path_factory)


@pytest.fixture(scope="module")
def salida_resume(tmp_path_factory):
    return _ejecutar_escenario("resume", tmp_path_factory)


@pytest.fixture(scope="module")
def salida_effort(tmp_path_factory):
    return _ejecutar_escenario("effort", tmp_path_factory)


def _json_de(proceso) -> dict:
    for linea in proceso.stdout.splitlines():
        if linea.startswith("{"):
            return json.loads(linea)
    return {}


def test_events_streams_the_turn_events(salida_stream):
    """`mag run --events` writes each new event as a JSON line on stderr."""
    _, proceso, datos = salida_stream
    assert datos["rc"] == 0, proceso.stdout[-2000:] + proceso.stderr[-2000:]
    assert datos["eventos_stream"] >= 2


def test_resume_continues_the_same_conversation(salida_resume):
    """`mag run --resume <id>` follows the conversation its id names."""
    _, proceso, datos = salida_resume
    primero, segundo = datos["primero"], datos["segundo"]
    assert datos["rc"] == 0, proceso.stdout[-2000:] + proceso.stderr[-2000:]
    assert primero["ok"] is True and segundo["ok"] is True
    assert primero["conversation_id"] == segundo["conversation_id"]
    assert segundo["status"] == "finished"
    historial = json.dumps(datos["usuario_ultimo"], ensure_ascii=False)
    assert "lista src/" in historial
    assert "otra vez" in historial


def test_effort_reaches_the_provider_call(salida_effort):
    """`mag run --effort <valor>` overrides the profile's reasoning effort."""
    _, proceso, datos = salida_effort
    assert datos["rc"] == 0, proceso.stdout[-2000:] + proceso.stderr[-2000:]
    assert datos["esfuerzo"] == ["high", "high"]


def test_effort_override_helper() -> None:
    from multiagentg.infrastructure.agent_server.headless import _con_esfuerzo

    base = {"model": "m", "reasoning_effort": "none"}
    assert _con_esfuerzo(base, "")["reasoning_effort"] == "none"
    assert _con_esfuerzo(base, "  ")["reasoning_effort"] == "none"
    assert _con_esfuerzo(base, "high")["reasoning_effort"] == "high"
    assert _con_esfuerzo({}, "low") == {"reasoning_effort": "low"}
    assert base["reasoning_effort"] == "none", "the helper must not mutate its input"


@pytest.mark.parametrize("nombre_fixture", CASOS)
def test_cada_fixture_de_escenario_exige_tmux_antes_de_la_sonda(
    nombre_fixture, monkeypatch, tmp_path_factory
):
    fixture = globals().get(f"salida_{nombre_fixture}")
    assert fixture is not None, f"falta la fixture independiente {nombre_fixture}"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda herramienta: None)

    def sonda_prohibida(*args, **kwargs):
        raise AssertionError("la sonda empezó sin el prerrequisito")

    monkeypatch.setattr(subprocess, "run", sonda_prohibida)
    try:
        fixture._get_wrapped_function()(tmp_path_factory)
    except BaseException as error:
        fallo = error
    else:
        raise AssertionError("la fixture aceptó un entorno sin tmux")

    assert isinstance(fallo, AssertionError)
    assert "tmux" in str(fallo)
    assert "Debian/Ubuntu: sudo apt-get install tmux" in str(fallo)


def test_la_corrida_acaba_finished_y_contesta(salida_finish):
    _, proceso, datos = salida_finish
    resultado = _json_de(proceso)
    assert datos["rc"] == 0
    assert resultado["ok"] is True
    assert resultado["status"] == "finished"
    assert resultado["blocked"] == []
    assert resultado["messages"], "el agente dejó al menos un mensaje"
    # El listado llegó al modelo por una observación de la herramienta
    # `terminal`: el bucle corrió de verdad, con herramienta y todo. La salida
    # es la del shell del sistema (pwsh en Windows), por eso se busca el
    # nombre del directorio y no una columna concreta.
    assert "src" in datos["tool_text"]
    assert "Action rejected" not in datos["tool_text"]


def test_a_run_in_plan_is_told_once_where_its_plans_go(salida_plan, salida_finish):
    _, process, data = salida_plan
    assert data["rc"] == 0, process.stdout[-2000:]
    assert data["plans"] == 1
    assert salida_finish[2]["plans"] == 0


def test_la_puerta_deniega_sin_nadie_delante(salida_blocked):
    _, proceso, datos = salida_blocked
    resultado = _json_de(proceso)
    assert resultado["permission"] == "preguntar"
    motivos = " ".join(resultado["blocked"])
    assert "sin nadie delante" in motivos
    assert "automatico" in motivos
    # Lo que el agente vio fue el rechazo, no el listado: no se ejecutó nada.
    assert "Action rejected" in datos["tool_text"]
    assert "LastWriteTime" not in datos["tool_text"]


def test_sin_prompt_no_se_queda_esperando(salida_sin_prompt):
    _, proceso, datos = salida_sin_prompt
    assert datos["rc"] == 1
    assert "prompt" in proceso.stdout


def test_el_modo_guardado_se_restaura(tmp_path_factory):
    """La corrida escribe el modo en el estado mientras corre, no para siempre.

    Sin `--permission`, el modo guardado se respeta; si ese es `preguntar`,
    que pide confirmaciones, la corrida usa `automatico` (el modo que la
    política de corridas sin supervisión nombra para trabajar sin nadie
    delante). El `prefs.toml` que eso escribe se vuelve a dejar como estaba,
    para que un `mag run` no cambie el modo que ve el canvas.
    """
    from multiagentg.infrastructure.agent_server.headless import (
        _permission_for_run,
        _permission_of_run,
    )

    raiz = tmp_path_factory.mktemp("prefs-check")
    previo = os.environ.get("MULTIAGENTG_HOME")
    os.environ["MULTIAGENTG_HOME"] = str(raiz)
    try:
        # Sin prefs.toml el estado está en `preguntar` (el defecto del
        # producto): la corrida usa `automatico` y lo dice.
        usado, guardado = _permission_of_run("")
        assert (usado, guardado) == ("automatico", "preguntar")
        prefs = raiz / "prefs.toml"
        with _permission_for_run(usado):
            assert prefs.exists()
        # El fichero no existía: la corrida se lo lleva al acabar.
        assert not prefs.exists()

        # Con el modo guardado en `automatico` se respeta tal cual, y el
        # fichero queda con los bytes de antes.
        original = '[agent]\nmode = "build"\npermission = "automatico"\n'
        prefs.write_text(original, encoding="utf-8")
        usado, guardado = _permission_of_run("")
        assert (usado, guardado) == ("automatico", "automatico")
        with _permission_for_run(usado):
            assert "automatico" in prefs.read_text(encoding="utf-8")
        assert prefs.read_text(encoding="utf-8") == original
    finally:
        if previo is None:
            os.environ.pop("MULTIAGENTG_HOME", None)
        else:
            os.environ["MULTIAGENTG_HOME"] = previo


def test_los_codigos_de_salida_dicen_como_acabo():
    """El código de salida es el resultado legible por máquina de siempre."""
    from multiagentg.infrastructure.agent_server.headless import RunResult

    def resultado(status: str = "finished", timed_out: bool = False) -> RunResult:
        return RunResult(
            status=status,
            text="",
            conversation_id="x",
            messages=(),
            blocked=(),
            permission="automatico",
            stored_permission="preguntar",
            timed_out=timed_out,
        )

    assert resultado().exit_code() == 0
    assert resultado().ok is True
    assert resultado(status="waiting_for_confirmation").exit_code() == 3
    assert resultado(status="error").exit_code() == 4
    assert resultado(status="stuck").exit_code() == 4
    assert resultado(timed_out=True).exit_code() == 5
    assert resultado(timed_out=True).ok is False


def test_el_prompt_viene_de_argv_o_de_stdin():
    """Las palabras de argv se juntan; sin ellas, la entrada estándar entera."""
    from multiagentg.infrastructure.agent_server.headless import (
        HeadlessNotReady,
        prompt_of,
    )

    assert prompt_of(["lista", "src/"]) == "lista src/"

    class Entrada:
        def __init__(self, tty: bool) -> None:
            self._tty = tty

        def isatty(self) -> bool:
            return self._tty

        def read(self) -> str:
            return "  lista src/\n"

    previo = sys.stdin
    sys.stdin = Entrada(tty=False)
    try:
        assert prompt_of([]) == "lista src/"
        sys.stdin = Entrada(tty=True)
        with pytest.raises(HeadlessNotReady):
            prompt_of([])
    finally:
        sys.stdin = previo


class _RespuestaFinalizacion:
    def __init__(self, status_code, cuerpo) -> None:
        self.status_code = status_code
        self._cuerpo = cuerpo

    def json(self):
        return self._cuerpo


class _ClienteFinalizacion:
    """A run whose final events and status change until its task settles."""

    def __init__(self, conversacion, estados, listo) -> None:
        self.conversacion = conversacion
        self._estados = iter(estados)
        self._estado = estados[-1]
        self._listo = listo
        self.lecturas_eventos = 0
        self.interrupciones = 0

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        pass

    def post(self, ruta, **kwargs):
        if ruta == "/api/conversations":
            return _RespuestaFinalizacion(201, {"id": self.conversacion})
        if ruta.endswith("/interrupt"):
            self.interrupciones += 1
            return _RespuestaFinalizacion(200, {})
        raise AssertionError(ruta)

    def get(self, ruta, **kwargs):
        if ruta.endswith("/events/search"):
            self.lecturas_eventos += 1
            items = []
            if self.lecturas_eventos > 1:
                items = [
                    {
                        "kind": "UserRejectObservation",
                        "rejection_reason": "corrida sin nadie delante: modo automatico",
                    }
                ]
            return _RespuestaFinalizacion(200, {"items": items})
        self._estado = next(self._estados, self._estado)
        return _RespuestaFinalizacion(200, {"execution_status": self._estado})

    def listo(self) -> bool:
        return self._listo(self)


def _montar_finalizacion(monkeypatch, cliente) -> None:
    from multiagentg.infrastructure.agent_server import agent_server
    from multiagentg.infrastructure.mcp import configuracion

    tarea = SimpleNamespace(done=cliente.listo)
    event_service = SimpleNamespace(_run_task=tarea)
    servicio = SimpleNamespace(
        _event_services={UUID(cliente.conversacion): event_service}
    )
    app = SimpleNamespace(
        state=SimpleNamespace(conversation_service=servicio),
    )
    monkeypatch.setattr(agent_server, "create_app", lambda **kwargs: app)
    # A faked server has no settings store to read the MCP servers from.
    monkeypatch.setattr(configuracion, "para_una_conversacion", dict)
    monkeypatch.setattr(
        "fastapi.testclient.TestClient", lambda *args, **kwargs: cliente
    )


def test_la_corrida_espera_el_rechazo_que_llega_con_el_cierre(monkeypatch, tmp_path):
    """REST finished is advisory until the vendored run task has settled."""
    from multiagentg.infrastructure.agent_server import headless

    conversacion = "00000000-0000-0000-0000-000000000000"
    cliente = _ClienteFinalizacion(
        conversacion,
        ["finished", "running", "finished"],
        lambda actual: actual.lecturas_eventos >= 2,
    )
    _montar_finalizacion(monkeypatch, cliente)
    monkeypatch.setattr(headless, "POLL_S", 0)

    resultado = headless._run_conversation(
        llm={},
        prompt="lista",
        trabajo=tmp_path,
        estado=tmp_path,
        timeout_s=1,
        permiso="preguntar",
        guardado="automatico",
        agente="declarado",
    )

    assert cliente.lecturas_eventos > 1
    assert cliente.interrupciones == 0
    assert "sin nadie delante" in " ".join(resultado.blocked)
    assert resultado.status == "finished"
    assert resultado.conversation_id == conversacion
    assert resultado.permission == "preguntar"
    assert resultado.stored_permission == "automatico"
    assert resultado.agent == "declarado"
    assert resultado.timed_out is False
    assert resultado.text == ""
    assert resultado.messages == ()


def test_el_timeout_interrumpe_mientras_el_cierre_no_se_estabiliza(
    monkeypatch, tmp_path
):
    """Finalization keeps the old bounded interrupt path when the task never settles."""
    from multiagentg.infrastructure.agent_server import headless

    conversacion = "00000000-0000-0000-0000-000000000001"
    cliente = _ClienteFinalizacion(
        conversacion,
        ["finished"],
        lambda actual: False,
    )
    _montar_finalizacion(monkeypatch, cliente)
    monkeypatch.setattr(headless, "POLL_S", 0)

    resultado = headless._run_conversation(
        llm={},
        prompt="lista",
        trabajo=tmp_path,
        estado=tmp_path,
        timeout_s=0,
        permiso="preguntar",
        guardado="preguntar",
    )

    assert resultado.timed_out is True
    assert resultado.exit_code() == 5
    assert cliente.interrupciones == 1
    assert cliente.lecturas_eventos == 21
    assert "sin nadie delante" in " ".join(resultado.blocked)
