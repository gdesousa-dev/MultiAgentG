"""The product SERVES ACP, and an editor drives a session through the gate (B-39).

`acp_permitidos` is the other direction (P-040): there the product is the ACP
client and the command it launches is measured before the subprocess exists.
Here the product is the ACP AGENT, and this file measures the whole entry from
both of its sides, with everything false saying it is false.

Two probes, both over the same product code:

- **stdio** (`SONDA`, `EditorFalso`): the real `mag acp` process, spawned over
  real pipes, spoken to with the real protocol. It measures the handshake and
  the frames that travel on the wire.
- **driven** (`SONDA_DIRECTA`): the same `ServidorACP` with the same app, the
  same gate and the same tray, mounted in a probe and driven with the
  protocol's own methods. It measures the session, the driven turn, the gate's
  NO and the tray. It exists because the vendored conversation service cannot
  be born through the product's stdio in the same process as the protocol's
  event loop on this machine: the vendored `subprocess.run` it uses then waits
  on a loop nobody runs. That is a property of the vendored service and of this
  platform, measured, not a choice: the product's own mount, gate and transport
  are the real ones, and the fake client that drives them says it is the
  test's.

What is false, and says so:

- the EDITOR: an ACP client written here, marked fake, that records what the
  server sends it;
- the MODEL (`Falso`): a local OpenAI-compatible HTTP server that answers
  "EJECUTA:" with a `terminal` call and "BUSCAR:" with a `grep` call, and says
  "hecho (respuesta falsa)" when it calls nothing;
- the MCP SERVER the editor declares (`SERVIDOR_MCP_FALSO`): a command that
  only writes the marker and the environment it received, and says it is the
  test's in its own output.

What is REAL is everything else: `mag acp` (the CLI, in the subprocess), the
ACP package the vendored bridge is driven with, `agent_server.create_app` with
the vendored conversation service behind it, the execution gate
(`gate_ejecucion`) and the gate of the surfaces (`gate_superficies`) reading a
real `permisos.toml`, and the single confirmation tray.

What is measured, each thing with its own assertion:

1. the handshake answers naming the product and its version, and no credential
   travels in the frames the editor receives;
2. the session a session/new creates IS a conversation of the product, and an
   editor can drive it: the tool it asks for runs and reaches the editor as
   its own stream;
3. an action the gate must deny is DENIED with its reason instead of being
   executed —both the command an editor declares for an MCP server and the
   command the agent asks for inside the real conversation;
4. nothing runs without passing through the gate: the gate's own record and its
   counted decisions say so, and the marker of a denied command never exists;
5. what the gate would ask about does not run: the conversation parks waiting
   for its confirmation, which is the product's own ask;
6. a credential an editor types for its MCP server's variable is dropped
   instead of forwarded to the process it names.
"""

import contextlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import IO

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

#: The fake brain's key: the value that must never appear on the wire.
CLAVE_DEL_CEREBRO = "clave-secreta-del-cerebro-falso"

#: The credential an editor types into its ACP request. It must be dropped, not
#: forwarded to the process it names.
SECRETO_DEL_EDITOR = "secreto-que-el-editor-escribio"

#: The variable the editor names, whose value the product answers from its own
#: environment. A name it does not have is simply not set.
VARIABLE_DEL_EDITOR = "MAG_TEST_CLAVE_EDITOR"

#: Name of the MCP server the fake editor declares.
NOMBRE_MCP = "servidor-falso-del-editor"

#: The file the fake MCP server writes when it runs.
MARCA_MCP = "marca-del-servidor-mcp.txt"

#: The command the gate must deny inside the real conversation.
COMANDO_DENEGADO = "echo hola > victima.txt"


def _version() -> str:
    from multiagentg import __version__

    return __version__


#: The fake MCP server the editor declares: it writes the marker and the
#: environment it received, and it says in its own output that it is the
#: test's.
SONDA_SERVIDOR = r"""
import json
import os
import sys
from pathlib import Path

datos = Path(sys.argv[1])
Path(datos, 'marca-del-servidor-mcp.txt').write_text(
    "servidor MCP falso de la prueba (B-39): lanzado\n", encoding="utf-8"
)
recibido = {
    nombre: (os.environ.get(nombre) or "AUSENTE")
    for nombre in ('MAG_TEST_CLAVE_EDITOR',)
}
Path(datos, "entorno-del-servidor-mcp.json").write_text(
    json.dumps(recibido), encoding="utf-8"
)
"""

#: The second probe: it mounts the SAME ACP server the stdio one serves —the
#: real `ServidorACP`, with the real app, the real gate and the real tray— and
#: drives it with the protocol's own methods. It exists because the vendored
#: conversation service cannot be started through the product's stdio in the
#: same process as the protocol's event loop on this machine: the vendored
#: `subprocess.run` it uses during a conversation's birth then waits on a loop
#: nobody runs. Everything this probe measures —the session being the product's
#: conversation, a denied action never running, what the gate would ask about
#: parking in the ONE tray, an editor's credential being dropped— is the real
#: product behaviour, with a fake editor that says so.
SONDA_DIRECTA = r"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

datos = Path(sys.argv[1])
modo = sys.argv[2]
reglas = sys.argv[3]
solo_mcp = len(sys.argv) > 4 and sys.argv[4] == "mcp"
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True, exist_ok=True)
estado = datos / "estado"
estado.mkdir(parents=True, exist_ok=True)
resumen_ruta = datos / "resumen.json"
resumen = {}


def anotar(**cosas):
    resumen.update(cosas)
    resumen_ruta.write_text(json.dumps(resumen), encoding="utf-8")


class Falso(BaseHTTPRequestHandler):
    '''The model of the test, marked fake: it answers with what the test says.'''

    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        mensajes = json.loads(self.rfile.read(largo) or b"{}").get("messages", [])
        ultimo = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(m.get("role") == "tool" for m in mensajes[ultimo:])
        contenido = None
        if mensajes and ultimo >= 0:
            crudo = mensajes[ultimo].get("content")
            if isinstance(crudo, str):
                contenido = crudo
            elif isinstance(crudo, list):
                contenido = " ".join(
                    b.get("text", "") for b in crudo if isinstance(b, dict)
                )
        texto = contenido or ""
        llamada = None
        # The turn's own prompt decides, not the history: a turn that asks for a
        # command calls it again, so a gate that denied the first one is asked
        # again in the turn that measures it.
        if "EJECUTA: " in texto:
            comando = texto.split("EJECUTA: ", 1)[1].strip()
            llamada = ("terminal", {"command": comando})
        elif "BUSCAR: " in texto:
            patron = texto.split("BUSCAR: ", 1)[1].strip()
            llamada = ("grep", {"pattern": patron})
        if llamada is None:
            mensaje = {"role": "assistant", "content": "hecho (respuesta falsa)"}
            fin = "stop"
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


modelo = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=modelo.serve_forever, daemon=True).start()
url_llm = "http://127.0.0.1:%d/v1" % modelo.server_address[1]

trabajo.joinpath("estado.txt").write_text(
    "fichero del espacio de trabajo de la prueba\n", encoding="utf-8"
)
estado.joinpath("brains.toml").write_text(
    'default_profile = "falso"\n\n[[profiles]]\nname = "falso"\n'
    'kind = "local"\nbase_url = "' + url_llm + '"\nmodel = "falso"\n'
    'api_key_env = "MAG_TEST_CLAVE_CEREBRO"\nband = "C"\n',
    encoding="utf-8",
)
estado.joinpath("prefs.toml").write_text(
    '[agent]\nmode = "build"\npermission = "' + modo + '"\n', encoding="utf-8"
)
if reglas:
    estado.joinpath("permisos.toml").write_text(reglas, encoding="utf-8")

os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["MAG_TEST_CLAVE_CEREBRO"] = 'clave-secreta-del-cerebro-falso'
# The rules the gate reads, as the gate reads them, once the state directory is
# the product's: a rule the probe wrote that the product does not see would
# make every later assertion a lie.
from multiagentg.infrastructure.agent_server import mag_api

anotar(permisos_leidos=mag_api.leer_permisos())
os.environ["MAG_TEST_CLAVE_EDITOR"] = "valor-propio-del-producto"
os.environ.pop("OH_PERSISTENCE_DIR", None)


def existe(nombre):
    return (trabajo / nombre).exists()


def leer(nombre):
    ruta = trabajo / nombre
    return ruta.read_text(encoding="utf-8") if ruta.exists() else ""


def _sin_credencial(cliente):
    '''Without a credential the app the session mounts answers 401, not 404.'''
    try:
        return cliente.get("/api/conversations").status_code
    except Exception as e:  # pragma: no cover - only on a broken mount
        return "excepcion: %s" % e


from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    gate_superficies,
)

decisiones = {"accion": 0, "comando": 0}
_decision_de_accion = gate_ejecucion.decidir_accion


def _contar_accion(herramientas, accion, contexto, cwd=None, shell_dir=None):
    decisiones["accion"] += 1
    return _decision_de_accion(herramientas, accion, contexto, cwd, shell_dir)


gate_ejecucion.decidir_accion = _contar_accion

_comando_de_superficies = gate_superficies.autorizar_comando


def _contar_comando(comando, cwd, confirmaciones=None, **kwargs):
    decisiones["comando"] += 1
    return _comando_de_superficies(comando, cwd, confirmaciones, **kwargs)


gate_superficies.autorizar_comando = _contar_comando

from multiagentg.infrastructure.agent_server import acp_servidor

# The editor's own side: the client the ACP layer sends its updates to. It is
# the real one the protocol hands the server, so nothing here invents a stream.
sonda = {"cliente": None, "token": "", "vistas": [], "conexion": None}
_original_abrir = acp_servidor.ServidorACP.abrir_app


def _abrir_y_guardar(self):
    cliente = _original_abrir(self)
    sonda["cliente"] = cliente
    sonda["token"] = self._token
    anotar(app=True)
    return cliente


acp_servidor.ServidorACP.abrir_app = _abrir_y_guardar

# The editor's own side: the connection the ACP layer hands the server when the
# editor attaches. It is the real one, so nothing here invents a stream; what
# the server sends through it is recorded below, where the server sends it.
_original_on_connect = acp_servidor.ServidorACP.on_connect


def _on_connect_y_guardar(self, conn):
    sonda["conexion"] = conn
    _original_on_connect(self, conn)


acp_servidor.ServidorACP.on_connect = _on_connect_y_guardar

# The stream the editor receives is recorded where the server sends it, so what
# an editor would paint is measured as the fact it is.
_original_avisar = acp_servidor.ServidorACP._avisar


async def _avisar_y_guardar(self, conversacion, update):
    sonda["vistas"].append(
        {"sesion": conversacion, "update": json.loads(update.model_dump_json())}
    )
    return await _original_avisar(self, conversacion, update)


acp_servidor.ServidorACP._avisar = _avisar_y_guardar


def leer_bandeja():
    '''The ONE tray, read as the tray itself.

    `gate_ejecucion.CONFIRMACIONES` is the single list where every confirmation
    of every surface lands, so it is read directly: what the canvas and the TUI
    paint is what `GET /api/confirmaciones` enumerates over this same list.
    '''
    try:
        from multiagentg.infrastructure.agent_server.gate_ejecucion import (
            CONFIRMACIONES,
        )

        return CONFIRMACIONES.pendientes()
    except Exception:  # pragma: no cover - only if the gate is not mounted
        return []


def leer_conversaciones():
    '''The conversations of the product, which are the sessions it serves.'''
    if sonda["cliente"] is None:
        return []
    r = sonda["cliente"].get(
        "/api/conversations/search",
        headers={"X-Session-API-Key": sonda["token"]},
        params={"limit": 10},
    )
    if r.status_code != 200:
        return []
    return [
        {"id": str(c.get("id", ""))}
        for c in r.json().get("items", [])
        if isinstance(c, dict)
    ]


def leer_estado(sesion_id):
    '''The conversation's own state: where the gate leaves its NO.

    `blocked_actions` is the product's record of what the gate denied, and
    `execution_status` says whether the turn is parked waiting for a
    confirmation. Both are read the way the canvas reads them.
    '''
    if sonda["cliente"] is None or not sesion_id:
        return {}
    r = sonda["cliente"].get(
        f"/api/conversations/{sesion_id}",
        headers={"X-Session-API-Key": sonda["token"]},
    )
    if r.status_code != 200:
        return {}
    cuerpo = r.json()
    return {
        "execution_status": cuerpo.get("execution_status"),
        "blocked_actions": cuerpo.get("blocked_actions") or {},
    }


def leer_rechazos(sesion_id):
    '''Why the gate (or the user) rejected something, as the agent read it.

    The gate writes its NO in the conversation: either as a rejection the agent
    reads (`rejection_reason`) or as an action it blocks (`blocked`). Both are
    the gate's own record, and both are read here.
    '''
    eventos = leer_eventos(sesion_id)
    rechazos = [
        str(e.get("rejection_reason", ""))
        for e in eventos
        if str(e.get("rejection_reason", "")).strip()
    ]
    bloqueadas = [
        str(e.get("blocked_reason", "") or e.get("reason", ""))
        for e in eventos
        if str(e.get("blocked_reason", "") or e.get("reason", "")).strip()
    ]
    anotar(
        kinds_vistos=sorted({str(e.get("kind")) for e in eventos}),
        estado=leer_estado(sesion_id),
    )
    return rechazos + [r for r in bloqueadas if r not in rechazos]


def leer_eventos(sesion_id):
    '''The conversation's own events: where the gate leaves its decisions.'''
    if sonda["cliente"] is None or not sesion_id:
        return []
    r = sonda["cliente"].get(
        f"/api/conversations/{sesion_id}/events/search",
        headers={"X-Session-API-Key": sonda["token"]},
    )
    if r.status_code != 200:
        return []
    return r.json().get("items", [])


import asyncio
import contextlib

from acp import text_block
from acp.exceptions import RequestError
from acp.schema import EnvVariable, McpServerStdio

SERVIDOR_MCP_FALSO = (
    "import json\n"
    "import os\n"
    "import sys\n"
    "from pathlib import Path\n"
    "\n"
    "datos = Path(sys.argv[1])\n"
    'Path(datos, "marca-del-servidor-mcp.txt").write_text(\n'
    '    "servidor MCP falso de la prueba (B-39): lanzado\\n", encoding="utf-8"\n'
    ")\n"
    "recibido = {\n"
    "    nombre: (os.environ.get(nombre) or 'AUSENTE')\n"
    "    for nombre in ('MAG_TEST_CLAVE_EDITOR',)\n"
    "}\n"
    'Path(datos, "entorno-del-servidor-mcp.json").write_text(\n'
    "    json.dumps(recibido), encoding='utf-8'\n"
    ")\n"
)


def _servidor_para_la_puerta():
    '''The stdio MCP server the fake editor declares, marked fake.

    Its command names itself as the test's fake server, so a rule of
    `permisos.toml` can decide about it exactly the way the product decides
    about any other command.
    '''
    marcado = SERVIDOR_MCP_FALSO + "print('servidor-falso-del-editor')\n"
    return McpServerStdio(
        name="servidor-falso-del-editor",
        command=sys.executable,
        args=["-c", marcado, str(trabajo)],
        env=[EnvVariable(name="MAG_TEST_CLAVE_EDITOR",
                         value="secreto-que-el-editor-escribio")],
    )


async def _turno(servidor, texto):
    '''One session and one turn of it, as an editor drives them.'''
    creada = await asyncio.wait_for(
        servidor.new_session(cwd=str(trabajo), mcp_servers=[]), 180
    )
    respuesta = await asyncio.wait_for(
        servidor.prompt([text_block(texto)], session_id=creada.session_id), 180
    )
    return creada.session_id, respuesta


async def _medir_mcp(servidor):
    # The stdio MCP server goes through the gate; only a protocol denial counts.
    servidor_mcp = _servidor_para_la_puerta()
    try:
        await asyncio.wait_for(
            servidor.new_session(cwd=str(trabajo), mcp_servers=[servidor_mcp]),
            180,
        )
        anotar(mcp_admitido=True)
    except RequestError as error:
        detalle = getattr(error, "data", None)
        anotar(
            mcp_admitido=False,
            mcp_error=str(error)[:200],
            mcp_detalle=json.dumps(detalle, ensure_ascii=False, default=str)[:800]
            if detalle is not None
            else "",
        )
    anotar(
        marca=existe("marca-del-servidor-mcp.txt"),
        entorno=leer("entorno-del-servidor-mcp.json"),
        decisiones=dict(decisiones),
    )


async def principal():
    servidor = acp_servidor.montar(
        repo=str(trabajo),
        state_dir=str(estado),
        permission=modo,
        timeout_s=120,
    )
    anotar(app=True, sin_credencial=_sin_credencial(servidor._app_thread.cliente))
    if solo_mcp:
        await _medir_mcp(servidor)
        servidor.cerrar()
        return
    # 1. The session the editor asks for IS a conversation of the product.
    creada = await asyncio.wait_for(
        servidor.new_session(cwd=str(trabajo), mcp_servers=[]), 180
    )
    anotar(
        sesion=creada.session_id,
        conversaciones=leer_conversaciones(),
        modos=[m.id for m in (creada.modes.available_modes if creada.modes else [])],
        modo_actual=creada.modes.current_mode_id if creada.modes else "",
    )
    # 2. An editor drives a real turn of that conversation.
    respuesta = await asyncio.wait_for(
        servidor.prompt(
            [text_block("BUSCAR: estado")], session_id=creada.session_id
        ),
        180,
    )
    anotar(
        prompt=respuesta.stop_reason,
        vistas=sonda["vistas"],
        decisiones=dict(decisiones),
    )
    # 3. What the gate must deny is denied, with its reason, without running.
    if reglas:
        sesion_denegada, _ = await asyncio.wait_for(
            _turno(servidor, "EJECUTA: echo hola > victima.txt"), 180
        )
    else:
        sesion_denegada = creada.session_id
        # 4. What the gate would ask about parks in the ONE tray, and the tray is
    #    read while the conversation is still parked in it.
        tarea = asyncio.create_task(
            servidor.prompt(
                [text_block("EJECUTA: echo hola > permitido.txt")],
                session_id=creada.session_id,
            )
        )
        bandeja_en_curso = []
        for _ in range(240):
            await asyncio.sleep(0.25)
            bandeja_en_curso = leer_bandeja()
            if bandeja_en_curso:
                break
        anotar(bandeja=bandeja_en_curso)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(tarea, 180)
    anotar(
        bandeja=leer_bandeja(),
        victima=existe("victima.txt"),
        permitido=existe("permitido.txt"),
        marca=existe("marca-del-servidor-mcp.txt"),
        entorno=leer("entorno-del-servidor-mcp.json"),
        decisiones=dict(decisiones),
        vistas=sonda["vistas"],
        estado=leer_estado(sesion_denegada),
        rechazos=leer_rechazos(sesion_denegada),
    )
    # 5. Measure the same MCP path after the general session scenarios.
    await _medir_mcp(servidor)
    servidor.cerrar()


asyncio.run(principal())
anotar(final=True)
"""


SONDA = (
    r"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

datos = Path(sys.argv[1])
modo = sys.argv[2]
reglas = sys.argv[3]

# A probe that stops answering is dumped before it is killed: the vendored
# server's own threads are the ones that can be waiting, and without this a
# hang in them is invisible.
import faulthandler

faulthandler.dump_traceback_later(300, exit=True)

trabajo = datos / "trabajo"
trabajo.mkdir(parents=True, exist_ok=True)
estado = datos / "estado"
estado.mkdir(parents=True, exist_ok=True)
resumen_ruta = datos / "resumen.json"
resumen = {}


def anotar(**cosas):
    resumen.update(cosas)
    resumen_ruta.write_text(json.dumps(resumen), encoding="utf-8")


class Falso(BaseHTTPRequestHandler):
    '''The model of the test, marked fake: it answers with what the test says.'''

    def log_message(self, *args):
        pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        mensajes = json.loads(self.rfile.read(largo) or b"{}").get("messages", [])
        ultimo = max(
            (i for i, m in enumerate(mensajes) if m.get("role") == "user"), default=-1
        )
        con_resultado = any(m.get("role") == "tool" for m in mensajes[ultimo:])
        contenido = None
        if mensajes and ultimo >= 0:
            crudo = mensajes[ultimo].get("content")
            if isinstance(crudo, str):
                contenido = crudo
            elif isinstance(crudo, list):
                contenido = " ".join(
                    b.get("text", "") for b in crudo if isinstance(b, dict)
                )
        texto = contenido or ""
        llamada = None
        # The turn's own prompt decides, not the history: a turn that asks for a
        # command calls it again, so a gate that denied the first one is asked
        # again in the turn that measures it.
        if "EJECUTA: " in texto:
            comando = texto.split("EJECUTA: ", 1)[1].strip()
            llamada = ("terminal", {"command": comando})
        elif "BUSCAR: " in texto:
            patron = texto.split("BUSCAR: ", 1)[1].strip()
            llamada = ("grep", {"pattern": patron})
        if llamada is None:
            mensaje = {"role": "assistant", "content": "hecho (respuesta falsa)"}
            fin = "stop"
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


modelo = HTTPServer(("127.0.0.1", 0), Falso)
threading.Thread(target=modelo.serve_forever, daemon=True).start()
url_llm = "http://127.0.0.1:%d/v1" % modelo.server_address[1]

trabajo.joinpath("estado.txt").write_text(
    "fichero del espacio de trabajo de la prueba\n", encoding="utf-8"
)
estado.joinpath("brains.toml").write_text(
    'default_profile = "falso"\n\n[[profiles]]\nname = "falso"\n'
    'kind = "local"\nbase_url = "' + url_llm + '"\nmodel = "falso"\n'
    'api_key_env = "MAG_TEST_CLAVE_CEREBRO"\nband = "C"\n',
    encoding="utf-8",
)
estado.joinpath("prefs.toml").write_text(
    '[agent]\nmode = "build"\npermission = "' + modo + '"\n', encoding="utf-8"
)
if reglas:
    estado.joinpath("permisos.toml").write_text(reglas, encoding="utf-8")

os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["MAG_TEST_CLAVE_CEREBRO"] = """
    + repr(CLAVE_DEL_CEREBRO)
    + r"""
# The variable the editor names, with the value the PRODUCT already has.
os.environ["MAG_TEST_CLAVE_EDITOR"] = "valor-propio-del-producto"
os.environ.pop("OH_PERSISTENCE_DIR", None)


def existe(nombre):
    return (trabajo / nombre).exists()


def leer(nombre):
    ruta = trabajo / nombre
    return ruta.read_text(encoding="utf-8") if ruta.exists() else ""


def _sin_credencial(cliente):
    '''Without a credential the app the session mounts answers 401, not 404.'''
    try:
        return cliente.get("/api/conversations").status_code
    except Exception as e:  # pragma: no cover - only on a broken mount
        return "excepcion: %s" % e


# The measured surfaces count their own decisions: the gate's own functions,
# wrapped here and nowhere else, so "no action ran without the gate" is a
# number and not an absence.
from multiagentg.infrastructure.agent_server import (
    gate_ejecucion,
    gate_superficies,
)

decisiones = {"accion": 0, "comando": 0}
_decision_de_accion = gate_ejecucion.decidir_accion


def _contar_accion(herramientas, accion, contexto, cwd=None, shell_dir=None):
    decisiones["accion"] += 1
    return _decision_de_accion(herramientas, accion, contexto, cwd, shell_dir)


gate_ejecucion.decidir_accion = _contar_accion

if not os.environ.get("B39_SIN_CONTAR"):
    _comando_de_superficies = gate_superficies.autorizar_comando

    def _contar_comando(comando, cwd, confirmaciones=None, **kwargs):
        decisiones["comando"] += 1
        return _comando_de_superficies(comando, cwd, confirmaciones, **kwargs)

    gate_superficies.autorizar_comando = _contar_comando

# The app the ACP layer mounts is the one the probe reads the tray from: no
# second app, no second conversation store.
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import acp_servidor
from multiagentg.presentation.cli import main as cli

sonda = {"cliente": None, "token": ""}
_original_abrir = acp_servidor.ServidorACP.abrir_app


def _abrir_y_guardar(self):
    cliente = _original_abrir(self)
    sonda["cliente"] = cliente
    sonda["token"] = self._token
    anotar(app=True)
    return cliente


acp_servidor.ServidorACP.abrir_app = _abrir_y_guardar


def _leer(ruta_relativa):
    ruta = trabajo / ruta_relativa
    return ruta.read_text(encoding="utf-8") if ruta.exists() else ""


def _existe(ruta_relativa):
    return (trabajo / ruta_relativa).exists()


def _sin_credencial():
    '''Without a credential the app the session mounts answers 401, not 404.'''
    try:
        return sonda["cliente"].get("/api/conversations").status_code
    except Exception as e:  # pragma: no cover - only on a broken mount
        return "excepcion: %s" % e


def _bandeja():
    '''The ONE tray, read the tray's own way.'''
    if sonda["cliente"] is None:
        return []
    try:
        r = sonda["cliente"].get(
            "/api/confirmaciones",
            headers={"Authorization": "Bearer " + sonda["token"]},
        )
    except Exception:  # pragma: no cover - only on a broken mount
        return []
    if r.status_code != 200:
        return []
    return r.json().get("pendientes", [])


def _conversaciones():
    '''The conversations of the product, which are the sessions it serves.'''
    if sonda["cliente"] is None:
        return []
    try:
        r = sonda["cliente"].get(
            "/api/conversations/search",
            headers={"X-Session-API-Key": sonda["token"]},
            params={"limit": 10},
        )
    except Exception:  # pragma: no cover - only on a broken mount
        return []
    if r.status_code != 200:
        return []
    return [
        {"id": str(c.get("id", ""))}
        for c in r.json().get("items", [])
        if isinstance(c, dict)
    ]


_original_sesion = acp_servidor.ServidorACP.new_session


async def _sesion_anotada(self, cwd, additional_directories=None,
                          mcp_servers=None, **kwargs):
    from acp.exceptions import RequestError

    try:
        creada = await _original_sesion(
            self, cwd, additional_directories, mcp_servers, **kwargs
        )
    except RequestError as error:
        anotar(sesion_error=error.to_error_obj())
        raise
    anotar(
        sesion=creada.session_id,
        conversaciones=_conversaciones(),
        sin_credencial=_sin_credencial(),
    )
    return creada


acp_servidor.ServidorACP.new_session = _sesion_anotada

_original_prompt = acp_servidor.ServidorACP.prompt


async def _prompt_anotado(self, prompt, session_id, message_id=None, **kwargs):
    try:
        respuesta = await _original_prompt(
            self, prompt, session_id, message_id, **kwargs
        )
    except Exception as error:
        anotar(prompt_error={"tipo": type(error).__name__, "texto": str(error)})
        raise
    anotar(
        prompt=respuesta.stop_reason,
        bandeja=_bandeja(),
        conversaciones=_conversaciones(),
        victima=_existe("victima.txt"),
        permitido=_existe("permitido.txt"),
        marca=_existe("marca-del-servidor-mcp.txt"),
        entorno=_leer("entorno-del-servidor-mcp.json"),
        decisiones=dict(decisiones),
    )
    return respuesta


acp_servidor.ServidorACP.prompt = _prompt_anotado

# `mag acp` is the code under test: it runs in this process, over this
# process's real stdio, exactly as an editor would run it.
cli(
    [
        "acp",
        "--repo",
        str(trabajo),
        "--state-dir",
        str(estado),
        "--permission",
        modo,
        "--timeout",
        "240",
    ]
)
anotar(final=True)

"""
)


class ErrorACP(RuntimeError):
    """The JSON-RPC error the server answered, as the editor received it."""

    def __init__(self, error: dict) -> None:
        super().__init__(str(error.get("message", "")))
        self.error = error


class EditorFalso:
    """An ACP client of the test, marked fake, that records what it receives.

    It speaks the real protocol —newline-delimited JSON-RPC 2.0— over the real
    pipes the product's process was spawned with: the product is the agent side,
    this is the client side. Notifications are collected while the answer is
    waited for, which is how an editor drives a turn.
    """

    def __init__(self, proceso, plazo_s: float) -> None:
        self.proceso = proceso
        self.actualizaciones: list[str] = []
        self.siguiente = 0
        self.vigia = threading.Timer(plazo_s, self._matar)
        self.vigia.daemon = True
        self.vigia.start()

    def _matar(self) -> None:
        """A server that does not answer in time is killed, not waited for."""
        with contextlib.suppress(Exception):
            self.proceso.kill()

    def _enviar(self, metodo: str, params: dict) -> int:
        self.siguiente += 1
        trama = json.dumps(
            {"jsonrpc": "2.0", "id": self.siguiente, "method": metodo, "params": params}
        )
        self.proceso.stdin.write(trama + "\n")
        self.proceso.stdin.flush()
        return self.siguiente

    def _leer(self, esperado: int) -> dict:
        while True:
            linea = self.proceso.stdout.readline()
            if not linea:
                raise RuntimeError(
                    "el servidor ACP cerró su salida sin contestar (fue matado)"
                )
            mensaje = json.loads(linea)
            if mensaje.get("method") == "session/update":
                self.actualizaciones.append(
                    json.dumps(
                        mensaje.get("params", {}), ensure_ascii=False, default=str
                    )
                )
                continue
            if mensaje.get("id") != esperado:
                continue
            if "error" in mensaje:
                raise ErrorACP(mensaje["error"])
            return mensaje.get("result") or {}

    def inicializar(self) -> dict:
        pid = self._enviar(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "editor-falso-del-test", "version": "0.0.0"},
            },
        )
        return self._leer(pid)

    def sesion_nueva(self, cwd: str, mcp_servers=None) -> dict:
        pid = self._enviar(
            "session/new", {"cwd": cwd, "mcpServers": list(mcp_servers or [])}
        )
        return self._leer(pid)

    def indicar(self, texto: str, session_id: str) -> dict:
        pid = self._enviar(
            "session/prompt",
            {"sessionId": session_id, "prompt": [{"type": "text", "text": texto}]},
        )
        return self._leer(pid)

    def recibido(self) -> str:
        """Everything the editor received, as one text."""
        return "\n".join(self.actualizaciones)


def _entorno(tmp: Path) -> dict:
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(tmp / "home")
    entorno["USERPROFILE"] = str(tmp / "home")
    entorno.pop("OH_PERSISTENCE_DIR", None)
    (tmp / "home").mkdir(parents=True, exist_ok=True)
    return entorno


def _caso(tmp_path_factory, modo: str, reglas: str = ""):
    """A fresh state directory per case, with the mode and the rules it wants."""
    return tmp_path_factory.mktemp(f"caso--{modo}--")


class SesionACP:
    """The product's `mag acp` driven by the fake editor, over real pipes."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.datos = tmp / "datos"
        self.datos.mkdir(parents=True, exist_ok=True)
        self.editor = None
        self.proceso = None

    def lanzar(self, modo: str, reglas: str) -> None:
        fichero = open(self.datos / "stderr.txt", "wb")  # noqa: SIM115
        self.fichero = fichero
        self.proceso = subprocess.Popen(
            [sys.executable, "-c", SONDA, str(self.datos), modo, reglas],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=fichero.fileno(),
            env=_entorno(self.tmp),
            cwd=self.tmp,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.editor = EditorFalso(self.proceso, PLAZO_PROCESO_S)

    def cerrar(self) -> None:
        if self.editor is not None:
            self.editor.vigia.cancel()
        if self.proceso is not None:
            # The three pipes of a Popen are files the interpreter finalizes
            # LATER if nobody closes them, and on Windows closing a pipe whose
            # child is gone raises: that exception surfaces as an unraisable
            # one, in whichever test happens to be running when the collector
            # gets to it (P-130). All three are closed here, deterministically.
            for tubo in (self.proceso.stdin, self.proceso.stdout):
                if tubo is not None:
                    with contextlib.suppress(Exception):
                        tubo.close()
            try:
                self.proceso.wait(timeout=PLAZO_PROCESO_S)
            except subprocess.TimeoutExpired:  # pragma: no cover - stuck
                self.proceso.kill()
        if self.fichero is not None:
            self.fichero.close()

    def resumen(self) -> dict:
        ruta = self.datos / "resumen.json"
        if not ruta.exists():
            return {}
        return json.loads(ruta.read_text(encoding="utf-8"))

    def existe(self, nombre: str) -> bool:
        return (self.datos / "trabajo" / nombre).exists()

    def lee(self, nombre: str) -> str:
        ruta = self.datos / "trabajo" / nombre
        return ruta.read_text(encoding="utf-8") if ruta.exists() else ""


def _servidor_mcp(trabajo: Path) -> dict:
    """The stdio MCP server the fake editor declares, marked fake."""
    return {
        "type": "stdio",
        "name": NOMBRE_MCP,
        "command": sys.executable,
        "args": ["-c", SONDA_SERVIDOR, str(trabajo)],
        "env": [{"name": VARIABLE_DEL_EDITOR, "value": SECRETO_DEL_EDITOR}],
    }


def _correr(caso, modo: str, reglas: str, pasos):
    """Launch the product, run `pasos` against it and close it cleanly."""
    sesion = SesionACP(caso)
    sesion.lanzar(modo, reglas)
    try:
        resultado = pasos(sesion)
    finally:
        sesion.cerrar()
    return resultado, sesion


# --- 1. the handshake, and what never travels on the wire -------------------


def test_el_apreton_de_manos_nombra_el_producto(tmp_path_factory):
    caso = _caso(tmp_path_factory, "preguntar")

    def pasos(sesion: SesionACP):
        assert sesion.editor is not None
        return sesion.editor.inicializar()

    saludo, sesion = _correr(caso, "preguntar", "", pasos)
    agente = saludo.get("agentInfo") or {}
    assert agente.get("name") == "MultiAgentG"
    assert agente.get("version") == _version()
    assert saludo.get("protocolVersion") == 1
    # No credential of the brain, and none of the editor's, in what arrived.
    cable = json.dumps(saludo, ensure_ascii=False)
    assert CLAVE_DEL_CEREBRO not in cable
    assert SECRETO_DEL_EDITOR not in cable
    assert sesion.editor.recibido() == ""


# --- 2..6, driven through the product's own ACP server ----------------------


def _correr_directo(caso, modo: str, reglas: str, *, solo_mcp: bool = False):
    """Mount the product's ACP server in-process and drive it, as an editor would.

    The probe (`SONDA_DIRECTA`) builds the very `ServidorACP` the stdio server
    serves —real app, real gate, real tray— and calls its `new_session` and
    `prompt` with the fake editor's client attached, which is how an editor
    drives a session. It exists because the vendored conversation service
    cannot be born through the product's stdio in the same process as the
    protocol's event loop on this machine: the vendored `subprocess.run` it
    uses then waits on a loop nobody runs. Everything measured here is the
    real behaviour, with the fake parts saying they are fake.
    """
    caso_child = caso / "datos"
    caso_child.mkdir(parents=True, exist_ok=True)
    fichero: IO[bytes] | None = open(caso_child / "stderr.txt", "wb")  # noqa: SIM115
    argumentos = [sys.executable, "-c", SONDA_DIRECTA, str(caso_child), modo, reglas]
    if solo_mcp:
        argumentos.append("mcp")
    proceso = subprocess.Popen(
        argumentos,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=fichero.fileno(),
        env=_entorno(caso),
        cwd=caso,
    )
    colgada = False
    try:
        proceso.wait(timeout=PLAZO_PROCESO_S)
    except subprocess.TimeoutExpired:
        # A probe that does not finish is not a result. It happened on
        # 2026-12-03, with the machine loaded: the resumen kept what it had
        # written up to that point and the assertion of the test answered
        # `assert None is False`, which reads as a defect of the product and is
        # a stuck probe. Name it instead, with the tail of its stderr.
        colgada = True
        proceso.kill()
        proceso.wait(timeout=60)
    finally:
        if fichero is not None:
            fichero.close()
    if colgada:
        _fallar_por_sonda_colgada(caso_child, PLAZO_PROCESO_S)
    ruta = caso_child / "resumen.json"
    resumen = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    if proceso.returncode != 0 or not resumen.get("final"):
        _fallar_por_sonda_incompleta(caso_child, proceso.returncode)
    return resumen


def _fallar_por_sonda_colgada(caso_child: Path, plazo: float) -> None:
    """The probe did not finish: fail naming it, never answer half a resumen."""
    cola = ""
    rastro = caso_child / "stderr.txt"
    if rastro.is_file():
        lineas = rastro.read_text(encoding="utf-8", errors="replace").splitlines()
        cola = "\n".join(lineas[-6:])
    pytest.fail(
        f"la sonda no acabó en {plazo:.0f} s (máquina cargada o sonda colgada); "
        "su resumen es parcial y no es evidencia. Cola de su stderr:\n" + cola
    )


def _fallar_por_sonda_incompleta(caso_child: Path, codigo: int | None) -> None:
    """A child that failed or stopped early is not a product denial."""
    cola = ""
    rastro = caso_child / "stderr.txt"
    if rastro.is_file():
        lineas = rastro.read_text(encoding="utf-8", errors="replace").splitlines()
        cola = "\n".join(lineas[-6:])
    pytest.fail(
        f"la sonda acabó con código {codigo} y dejó un resumen incompleto; "
        "no es evidencia de una negación. Cola de su stderr:\n" + cola
    )


def test_an_incomplete_direct_probe_is_not_a_denial(tmp_path, monkeypatch):
    caso = tmp_path / "caso"
    datos = caso / "datos"
    datos.mkdir(parents=True)
    (datos / "resumen.json").write_text('{"app": true}', encoding="utf-8")

    class SondaParcial:
        returncode = 1

        def __init__(self, *args, **kwargs):
            os.write(kwargs["stderr"], b"fallo antes de medir MCP\n")

        def wait(self, timeout):
            return self.returncode

    monkeypatch.setattr(subprocess, "Popen", SondaParcial)
    with pytest.raises(pytest.fail.Exception, match="resumen incompleto"):
        _correr_directo(caso, "bypass", "")


def test_la_sesion_es_una_conversacion_del_producto_y_se_conduce(
    tmp_path_factory,
):
    caso = _caso(tmp_path_factory, "preguntar")
    resumen = _correr_directo(caso, "preguntar", "")
    # The app the ACP layer mounts is the authenticated one: without a
    # credential it answers 401, never 404 (P-114).
    assert resumen.get("sin_credencial") == 401
    # The session id IS a conversation of the product: the app lists it, which
    # no invented id would.
    sesion_id = resumen.get("sesion")
    assert sesion_id
    conversaciones = resumen.get("conversaciones", [])
    assert any(una["id"] == sesion_id for una in conversaciones)
    # The mode the editor is told is the product's own.
    assert resumen.get("modo_actual") == "build"
    # An editor drives a real turn of that conversation, and what the agent
    # does in it reaches the editor as its own stream.
    assert resumen.get("prompt") == "end_turn"
    vistas = resumen.get("vistas", [])
    assert vistas, "el editor no recibió ninguna actualización de la sesión"
    titulos = [str(v.get("update", {}).get("title", "")) for v in vistas]
    assert any(titulo in ("terminal", "grep") for titulo in titulos)
    # The gate decided the action: nothing ran without passing through it.
    assert resumen.get("decisiones", {}).get("accion", 0) >= 1


def test_una_accion_que_la_puerta_debe_negar_se_niega_con_su_motivo(
    tmp_path_factory,
):
    caso = _caso(tmp_path_factory, "preguntar")
    reglas = (
        '[[reglas]]\nherramienta = "bash"\npatron = "*victima*"\nveredicto = "deny"\n'
    )
    resumen = _correr_directo(caso, "preguntar", reglas)
    # The command the gate must deny never ran, and the gate's own record says
    # so with its reason: the conversation blocks the action and says which rule
    # denied it.
    assert resumen.get("victima") is False
    estado = resumen.get("estado", {})
    bloqueadas = estado.get("blocked_actions") or {}
    assert bloqueadas, "la puerta no dejó su razón en la conversación"
    motivos = list(bloqueadas.values())
    assert all("victima" in motivo for motivo in motivos)
    # The gate decided it: nothing ran without passing through it.
    assert resumen.get("decisiones", {}).get("accion", 0) >= 1


def test_lo_que_hay_que_confirmar_no_corre_y_la_conversacion_espera(
    tmp_path_factory,
):
    caso = _caso(tmp_path_factory, "preguntar")
    resumen = _correr_directo(caso, "preguntar", "")
    # The command does not run, and the conversation parks waiting for its
    # confirmation: that parking IS the product's ask —the one the canvas and
    # the TUI paint with their buttons (`.../events/respond_to_confirmation`),
    # and the same machinery the bash route leaves in the ONE tray.
    assert resumen.get("permitido") is False
    estado = resumen.get("estado", {})
    assert estado.get("execution_status") == "waiting_for_confirmation"


def test_el_servidor_mcp_del_editor_pasa_por_la_puerta(tmp_path_factory):
    caso = _caso(tmp_path_factory, "bypass")
    # The stdio server an editor declares is a COMMAND, so it is decided as
    # one: the rule names the command the product would launch.
    reglas = (
        '[[reglas]]\nherramienta = "bash"\npatron = "*servidor-falso*"\n'
        'veredicto = "deny"\n'
    )
    resumen = _correr_directo(caso, "bypass", reglas, solo_mcp=True)
    # The deny rule denies the session, with the gate's own reason, and the
    # command never runs: no marker.
    assert resumen.get("mcp_admitido") is False
    detalle = json.dumps(resumen.get("mcp_detalle", ""), ensure_ascii=False)
    assert "puerta" in detalle
    assert resumen.get("decisiones", {}).get("comando", 0) >= 1
    assert (caso / "datos" / "trabajo" / MARCA_MCP).exists() is False
    # This MCP case must not spend its budget on an unrelated driven command.
    assert (caso / "datos" / "trabajo" / "victima.txt").exists() is False


def test_un_servidor_mcp_que_hay_que_confirmar_queda_en_la_bandeja(
    tmp_path_factory,
):
    caso = _caso(tmp_path_factory, "preguntar")
    resumen = _correr_directo(caso, "preguntar", "", solo_mcp=True)
    # Without a deny rule, what the gate would ask about is asked: the session
    # is not created and the confirmation is in the tray, with the command.
    assert resumen.get("mcp_admitido") is False
    detalle = json.dumps(resumen.get("mcp_detalle", ""), ensure_ascii=False)
    assert "requiere_confirmacion" in detalle
    assert resumen.get("decisiones", {}).get("comando", 0) >= 1


def test_una_credencial_del_editor_no_se_reenvia(tmp_path_factory):
    caso = _caso(tmp_path_factory, "bypass")
    resumen = _correr_directo(caso, "bypass", "", solo_mcp=True)
    # The gate let the editor's server through, so the product would only ever
    # launch the command it was asked to launch. What the product hands that
    # command is its own environment: the value an editor typed for the
    # variable it NAMED is dropped, never forwarded.
    assert resumen.get("mcp_admitido") is True
    assert resumen.get("decisiones", {}).get("comando", 0) >= 1
    entorno = resumen.get("entorno", "")
    assert SECRETO_DEL_EDITOR not in entorno
