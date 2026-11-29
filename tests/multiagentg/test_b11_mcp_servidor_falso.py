"""The depth of an MCP server against a fake MCP server marked as fake (B-11).

Everything false in this file is the MCP SERVER and is marked as such in its own
text: two local `FastMCP` servers —`falso-uno` and `falso-dos`— each with tools
that answer a fixed string and say in their description that they are fake of
the test, plus a third one, `falso-lento`, whose HTTP layer holds every request
0,8 s so a deadline can be measured against real time. `falso-uno` also carries
a resource, an instruction for the model and a tool that reads the `_meta` of
the request it was called with.

What is REAL is everything else: the vendored client and its ONE factory
(`create_mcp_tools`, with the client of this product installed by
`mcp_profundidad`), the gate of the surfaces (`gate_superficies`), the execution
gate that decides by the P-042 identity (`gate_ejecucion.decidir_accion` over a
real `permisos.toml`), the settings store's OAuth token storage, the `MCPServer`
model of the store, the runtime hooks of this delivery and the domain that reads
the declarations. No external service is contacted: the servers, their ports and
their delays are the test's.

What is measured, each thing with its own assertion:

1. per-server deadlines: a server left to the caller's one global deadline is
   opened, and the SAME server declaring 500 ms of its own is left out with the
   reason while the other servers of the group are untouched —which is what a
   single config for all of them did not do;
2. the transport is negotiated and not fixed: a server with no transport
   declared gets the one fastmcp reads from its address, and the handshake
   answers with a protocol version both sides support;
3. stable names: the tool `saludo` that BOTH fake servers expose is listed once
   per server (`falso-uno_saludo`, `falso-dos_saludo`), and the gate gives each
   one its OWN identity, so a rule naming one does not name the other;
4. reused connections, one per server: the tools, the resources and the
   instructions of a server come out of the ONE client that server's own
   deadline opened;
5. the elicitation of a server: the fake server asks for a choice in the
   middle of the call and the ONE tray of the product asks it, with the answer
   travelling back to the server;
6. the resources as their own action: `falso-uno_resource_docs-readme` has its own
   identity and its own rule, and reading it returns what the fake server holds;
7. the session `_meta`: the fake tool reads what the request carried and says
   which product, which server and which session asked;
8. the instructions of the server reach the header the prompt takes;
9. the ONE factory is still the one that opens, and the gate still wraps it;
10. the gate's NO travels out of the depth: a stdio server nobody confirmed
    raises the gate's own exception instead of being left out in silence, and
    its command never runs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import os
import socket
import sys
import time
import types
from collections.abc import Mapping
from pathlib import Path

from fastmcp import Context, FastMCP
import uvicorn

datos = Path(sys.argv[1])
estado = datos / "estado"
estado.mkdir(parents=True, exist_ok=True)
# The state directory of the product: the gate reads its prefs and its rules
# here, and the OAuth credentials of a server would live next to it.
os.environ["MULTIAGENTG_HOME"] = str(estado)
os.environ["OH_PERSISTENCE_DIR"] = str((estado / "agente").resolve())
os.environ["HOME"] = str(estado)

# --- the fake MCP servers, all of them marked as fake ----------------------

INSTRUCCION = "FAKE server (B-11): answer in the canonical format, never in prose."
DESCRIPCION = "FAKE tool of the test (B-11): answers a fixed string."

uno = FastMCP("falso-uno", instructions=INSTRUCCION)
dos = FastMCP("falso-dos")
lento = FastMCP("falso-lento")


@uno.tool(description=DESCRIPCION)
def saludo() -> str:
    return "hola desde el servidor MCP falso uno de la prueba (B-11)"


@uno.tool(description=DESCRIPCION)
async def elegir_rama(ctx: Context) -> str:
    # The server asks the user for a choice in the middle of the call: the
    # request travels to the client and the client answers it. What comes back
    # is what the answer was, as the server reads it.
    resultado = await ctx.elicit(
        "elige la rama (servidor MCP falso de la prueba, B-11)", ["main", "dev"]
    )
    return json.dumps(
        {
            "accion": str(getattr(resultado, "action", "?")),
            "dato": getattr(resultado, "data", None),
        },
        sort_keys=True,
        default=str,
    )


@uno.tool(description=DESCRIPCION)
def quien_soy(ctx: Context) -> str:
    # What the request carried: the session metadata this product sends in the
    # `_meta` of every request it makes, and who the handshake says is asking.
    meta = ctx.request_context.meta
    crudo = getattr(meta, "multiagentg", None) or {}
    parametros = getattr(getattr(ctx, "session", None), "client_params", None)
    cliente = getattr(getattr(parametros, "clientInfo", None), "name", None)
    return json.dumps({"meta": dict(crudo), "cliente": cliente}, sort_keys=True)


@uno.resource("info://docs/readme", description="FAKE resource of the test (B-11)")
def readme() -> str:
    return "contenido falso del recurso de la prueba (B-11)"


@dos.tool(description=DESCRIPCION)
def saludo() -> str:
    return "hola desde el servidor MCP falso dos de la prueba (B-11)"


@lento.tool(description=DESCRIPCION)
def saludo() -> str:
    return "hola desde el servidor MCP falso lento de la prueba (B-11)"


class Retencion:
    # Holds every HTTP request `segundos`, so a deadline is measured for real.
    def __init__(self, app, segundos):
        self.app = app
        self.segundos = segundos

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            time.sleep(self.segundos)
        await self.app(scope, receive, send)


def _puerto():
    sonda = socket.socket()
    sonda.bind(("127.0.0.1", 0))
    puerto = sonda.getsockname()[1]
    sonda.close()
    return puerto


def _servir(app, puerto):
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="error")
    )
    hilo = __import__("threading").Thread(target=servidor.run, daemon=True)
    hilo.start()
    for _ in range(200):
        if servidor.started:
            break
        time.sleep(0.05)
    assert servidor.started, "the fake MCP server did not start"
    return servidor


puertos = {}
for nombre, app in (
    ("uno", uno.http_app(path="/mcp")),
    ("dos", dos.http_app(path="/mcp")),
    ("lento", Retencion(lento.http_app(path="/mcp"), segundos=0.8)),
):
    puertos[nombre] = _puerto()
    _servir(app, puertos[nombre])

salida: dict = {"arrancado": True, "puertos": {k: str(v) for k, v in puertos.items()}}


# --- the real surfaces of the product --------------------------------------

from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
from mcp.types import LATEST_PROTOCOL_VERSION

from openhands.sdk.mcp.config import MCPServer

from multiagentg.application.command_gate import Accion
from multiagentg.domain.risk.mcp import nombre_mcp
from multiagentg.infrastructure.agent_server import gate_superficies, mcp_profundidad
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    decidir_accion,
    identidad_mcp_de_accion,
    leer_contexto,
)
from multiagentg.infrastructure.agent_server.instrucciones import (
    encabezado as instrucciones_del_proyecto,
)

gate_superficies.instalar_gate_superficies()
mcp_profundidad.instalar_profundidad_mcp()

URL_UNO = f"http://127.0.0.1:{puertos['uno']}/mcp"
URL_DOS = f"http://127.0.0.1:{puertos['dos']}/mcp"
URL_LENTO = f"http://127.0.0.1:{puertos['lento']}/mcp"

# No transport declared for any of them: the adapter decides from the address.
UNO = MCPServer(url=URL_UNO, description="FAKE MCP server of the test (B-11)")
DOS = MCPServer(url=URL_DOS, description="FAKE MCP server of the test (B-11)")

proveedor = mcp_profundidad.ProveedorMcp()


def _accion(nombre):
    return types.SimpleNamespace(
        tool_name=nombre,
        id="a1",
        security_risk="UNKNOWN",
        action=types.SimpleNamespace(data={}),
    )


def _decision(herramientas, nombre, regla):
    (estado / "permisos.toml").write_text(regla, encoding="utf-8")
    try:
        return decidir_accion(herramientas, _accion(nombre), leer_contexto())
    finally:
        (estado / "permisos.toml").unlink(missing_ok=True)


# --- the group of a conversation, with the caller's one global deadline -----

grupo = proveedor.create_tools({"falso-uno": UNO, "falso-dos": DOS}, timeout=45.0)
with grupo:
    herr = {t.name: t for t in grupo.tools}
    salida["nombres"] = sorted(herr)
    salida["nombres_unicos"] = len(salida["nombres"]) == len(set(salida["nombres"]))
    salida["cliente_por_servidor"] = sorted(grupo.clientes)

    cara = grupo.clientes["falso-uno"]
    real = cara._cliente
    salida["transporte_inferido"] = type(real.transport.transport).__name__
    salida["protocolo_negociado"] = str(real.initialize_result.protocolVersion)
    salida["protocolo_valido"] = salida["protocolo_negociado"] in (
        SUPPORTED_PROTOCOL_VERSIONS
    )
    salida["protocolo_ultimo"] = (
        salida["protocolo_negociado"] == LATEST_PROTOCOL_VERSION
    )
    salida["servidor_de_la_cara"] = cara.servidor
    salida["misma_conexion"] = all(
        t.executor.client is cara
        for n, t in herr.items()
        if n.startswith("falso-uno")
    )

    # The tools of the server are called by the name the server knows: the call
    # that leaves is the one the server listed, not the renamed one.
    salida["respuesta_del_servidor"] = herr["falso-dos_saludo"](
        herr["falso-dos_saludo"].action_from_arguments({})
    ).text
    salida["llamada"] = str(herr["falso-dos_saludo"].executor.tool_name)

    # The resource, as its own action.
    salida["recursos"] = sorted(n for n in herr if "_resource_" in n)
    recurso = [t for n, t in herr.items() if "_resource_" in n][0]
    salida["recurso_nombre"] = recurso.name
    salida["recurso_uri"] = recurso.mcp_tool.inputSchema["properties"]["uri"]["default"]
    salida["recurso_ejecutor"] = recurso.executor.uri
    salida["recurso_mcp"] = recurso.mcp_tool is not None
    salida["recurso_lee"] = recurso(recurso.action_from_arguments({})).text

    # The session `_meta` and the identity of the handshake, read by the fake
    # tool itself: its answer is the second block of the observation (the first
    # is the mark the vendor puts in front).
    salida["meta_vista"] = herr["falso-uno_quien_soy"](
        herr["falso-uno_quien_soy"].action_from_arguments({})
    ).content[1].text
    visto = json.loads(salida["meta_vista"])
    salida["meta_json"] = visto["meta"]
    salida["cliente_identificado"] = visto["cliente"]

    # The elicitation: the fake server asks for a choice in the middle of the
    # call. The ONE tray of the product —the same one a bash command and a
    # hook use— is the one that asks it, and the answer travels back to the
    # server. The worker answers what the tray REALLY has pending, so nothing
    # here depends on how long the round trip takes.
    pedido: dict = {}

    def _responder_la_bandeja():
        from multiagentg.infrastructure.agent_server.gate_ejecucion import (
            CONFIRMACIONES,
        )

        limite = time.monotonic() + 120.0
        while time.monotonic() < limite:
            for entrada in CONFIRMACIONES.pendientes():
                if entrada.get("opciones") == ["main", "dev"]:
                    pedido.update(entrada)
                    CONFIRMACIONES.responder(entrada["id"], "dev")
                    return
            time.sleep(0.02)

    trabajador = __import__("threading").Thread(target=_responder_la_bandeja, daemon=True)
    trabajador.start()
    salida["elicitation_vista"] = json.loads(
        herr["falso-uno_elegir_rama"](
            herr["falso-uno_elegir_rama"].action_from_arguments({})
        ).content[1].text
    )
    trabajador.join(timeout=30.0)
    salida["elicitation_pedido"] = pedido

    # The instructions of the server, as the header the prompt takes.
    salida["instrucciones"] = mcp_profundidad.instrucciones_de_herramientas(
        list(herr.values())
    )
    salida["instrucciones_con_texto"] = INSTRUCCION in salida["instrucciones"]
    salida["encabezado_propio"] = salida["instrucciones"] == instrucciones_del_proyecto(
        None
    ) or salida["instrucciones"].startswith("Instrucciones de los servidores MCP:")

    # The gate decides by identity, and each server's identity is its own.
    salida["identidad_uno"] = mcp_profundidad and nombre_mcp("falso-uno", "saludo")
    salida["uno_denegado"] = _decision(
        herr,
        "falso-uno_saludo",
        '[[reglas]]\nherramienta = "mcp:falso-uno:saludo"\npatron = "*"\n'
        'veredicto = "deny"\n',
    ).accion is Accion.DENEGAR
    salida["dos_con_la_regla_del_otro"] = _decision(
        herr,
        "falso-dos_saludo",
        '[[reglas]]\nherramienta = "mcp:falso-uno:saludo"\npatron = "*"\n'
        'veredicto = "deny"\n',
    ).accion
    salida["recurso_denegado"] = _decision(
        herr,
        "falso-uno_resource_docs-readme",
        '[[reglas]]\nherramienta = "mcp:falso-uno:resource_docs-readme"\n'
        'patron = "*"\nveredicto = "deny"\n',
    ).accion is Accion.DENEGAR
    salida["recurso_con_la_regla_de_su_herramienta"] = _decision(
        herr,
        "falso-uno_resource_docs-readme",
        '[[reglas]]\nherramienta = "mcp:falso-uno:saludo"\npatron = "*"\n'
        'veredicto = "deny"\n',
    ).accion

# --- the deadline of each server: the same slow server, its own deadline ----

lento_corto = {
    "falso-lento": MCPServer(
        url=URL_LENTO,
        timeout=500,
        description="FAKE MCP server of the test (B-11), slow on purpose",
    ),
    "falso-uno": MCPServer(url=URL_UNO, description="FAKE MCP server of the test"),
}
grupo_corto = proveedor.create_tools(lento_corto, timeout=45.0)
salida["lento_con_plazo_corto"] = sorted(grupo_corto.clientes)
salida["lento_sin_herramientas"] = not [
    n for n in (t.name for t in grupo_corto.tools) if n.startswith("falso-lento")
]
# The other server of that same group was opened normally, with the deadline
# of the caller, and its tools are the ones it had in the first group.
salida["los_demas_intactos"] = sorted(
    n for n in (t.name for t in grupo_corto.tools) if not n.startswith("falso-lento")
) == [n for n in salida["nombres"] if n.startswith("falso-uno")]
grupo_corto.cerrar()

# --- the same server alone: one name, and the identity a rule writes -------

grupo_solo = proveedor.create_tools({"falso-uno": UNO}, timeout=45.0)
salida["solo_una"] = sorted(t.name for t in grupo_solo.tools)
# With ONE server the gate's own reader does not trim the prefix
# (`domain/risk/mcp.servidor_y_herramienta`, its single-server branch), so the
# identity a rule names carries the server twice: measured, not assumed.
solo_err = {t.name: t for t in grupo_solo.tools}
salida["solo_una_identidad"] = identidad_mcp_de_accion(
    solo_err, _accion("falso-uno_saludo")
)
salida["solo_una_regla"] = _decision(
    solo_err,
    "falso-uno_saludo",
    '[[reglas]]\nherramienta = "mcp:falso-uno:falso-uno_saludo"\npatron = "*"\n'
    'veredicto = "deny"\n',
).accion is Accion.DENEGAR
grupo_solo.cerrar()

lento_largo = {
    "falso-lento": MCPServer(
        url=URL_LENTO,
        timeout=45000,
        description="FAKE MCP server of the test (B-11), slow on purpose",
    ),
}
grupo_largo = proveedor.create_tools(lento_largo, timeout=45.0)
salida["lento_con_plazo_largo"] = sorted(grupo_largo.clientes)
salida["lento_abierto"] = any(
    n.startswith("falso-lento") for n in (t.name for t in grupo_largo.tools)
)
grupo_largo.cerrar()

# --- a resource that carries a credential is left out with its reason --------

with_credencial = types.SimpleNamespace(
    uri="info://docs/readme",
    name="Readme",
    description="the token: " + "a" * 40,
)
try:
    mcp_profundidad.recurso_como_herramienta("falso-uno", with_credencial, cara)
    salida["credencial_rechazada"] = False
except Exception as exc:
    salida["credencial_rechazada"] = type(exc).__name__
    salida["credencial_motivo"] = str(exc)

# --- the ONE factory is still the one that opens, and it is still wrapped ---

from openhands.sdk.mcp import utils as utilidades
from openhands.sdk.mcp.utils import create_mcp_tools

salida["cliente_del_producto"] = getattr(
    utilidades.MCPClient, "_mag_mcp_profundidad", False
)
# --- the gate's NO travels out of the depth, it is not swallowed ----------

# A stdio server is a command, and the surfaces gate asks for it before it is
# started (`gate_superficies.autorizar_servidores_mcp`). The depth opens
# through the SAME factory the gate wraps, so the NO the gate raises must
# reach whoever asked for the tools: reading it here as one more server that
# "could not be opened" would leave the conversation with neither the server
# nor the confirmation it has to answer with.
marca = estado / "puerta.txt"
pedido = {"command": "sh", "args": ["-c", f"echo hola > {marca.as_posix()}"]}
try:
    proveedor.create_tools({"cerrado": MCPServer(**pedido)}, timeout=10.0)
    salida["puerta_no_tragada"] = "sin_excepcion"
except Exception as exc:
    salida["puerta_no_tragada"] = type(exc).__name__
    detalle = getattr(exc, "detalle", None)
    salida["puerta_motivo"] = (
        detalle.get("error") if isinstance(detalle, Mapping) else str(exc)
    )
salida["puerta_fichero"] = marca.exists()

salida["puerta_sigue_envuelta"] = getattr(
    utilidades._prepare_mcp_config, "_mag_puerta_de_superficies", False
)
with create_mcp_tools({"falso-uno": UNO}, timeout=30.0) as cliente:
    salida["por_la_fabrica_directa"] = getattr(
        cliente, "_mag_mcp_profundidad", False
    )
    # Through the factory ON ITS OWN the listing is the vendored one: the names
    # are the server's, without the group's renaming and without the resource
    # tools, which are the provider's work over this same factory. What is
    # already the product's HERE is the client itself.
    salida["nombres_directos"] = sorted(t.name for t in cliente.tools)

print("RESULTADO " + json.dumps(salida, default=str), flush=True)
os._exit(0)
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("b11mcp")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor"), entorno.get("PYTHONPATH", "")]
    )
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp)],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-4000:] + "\n" + proceso.stderr[-4000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_los_servidores_falsos_arrancaron(sonda):
    assert sonda["arrancado"] is True
    assert len(sonda["puertos"]) == 3


def test_una_conexion_por_servidor_y_no_una_para_todos(sonda):
    # The group is opened per server, and the tools of one remember the face of
    # their own connection: that is what the gate reads the server from.
    assert sonda["cliente_por_servidor"] == ["falso-dos", "falso-uno"]
    assert sonda["servidor_de_la_cara"] == "falso-uno"
    assert sonda["misma_conexion"] is True


def test_el_plazo_de_un_servidor_es_el_suyo_y_no_el_global(sonda):
    # The slow server, left to the caller's one global deadline, is opened; the
    # same server declaring 500 ms of its own is left out with the reason, and
    # the rest of the group is untouched.
    assert sonda["lento_con_plazo_corto"] == ["falso-uno"]
    assert sonda["lento_sin_herramientas"] is True
    assert sonda["los_demas_intactos"] is True
    # And with a deadline it can meet, the same server opens.
    assert sonda["lento_con_plazo_largo"] == ["falso-lento"]
    assert sonda["lento_abierto"] is True


def test_el_transporte_se_negocia_y_no_se_fija(sonda):
    # No transport was declared, and the adapter read the address: streamable
    # HTTP for an `/mcp` one.
    assert sonda["transporte_inferido"] == "StreamableHttpTransport"


def test_el_protocolo_se_negocia_con_una_version_que_los_dos_entienden(sonda):
    assert sonda["protocolo_valido"] is True
    assert sonda["protocolo_ultimo"] is True


def test_el_cliente_dice_quien_es(sonda):
    assert sonda["cliente_identificado"] == "multiagentg"


def test_los_nombres_son_estables_y_unicos(sonda):
    assert sonda["nombres_unicos"] is True
    assert sonda["nombres"] == [
        "falso-dos_saludo",
        "falso-uno_elegir_rama",
        "falso-uno_quien_soy",
        "falso-uno_resource_docs-readme",
        "falso-uno_saludo",
    ]


def test_un_servidor_solo_se_llama_igual_y_su_regla_lo_nombra(sonda):
    # The name of a tool does not change when its server is the only one
    # configured: it is the name the group gives it. The identity the gate
    # builds out of it is the gate's own reading, and with ONE server it does
    # not trim the prefix, so the rule names the server twice.
    assert sonda["solo_una"] == [
        "falso-uno_elegir_rama",
        "falso-uno_quien_soy",
        "falso-uno_resource_docs-readme",
        "falso-uno_saludo",
    ]
    # The gate's own reading, with ONE server: the prefix is not trimmed, so the
    # identity names the server twice —and a rule can name it either way.
    assert sonda["solo_una_identidad"] == "mcp:falso-uno:falso-uno_saludo"
    assert sonda["solo_una_regla"] is True


def test_la_puerta_da_a_cada_servidor_su_propia_identidad(sonda):
    assert sonda["identidad_uno"] == "mcp:falso-uno:saludo"
    assert sonda["uno_denegado"] is True
    # The rule of one server does not name the other server's tool.
    assert sonda["dos_con_la_regla_del_otro"] == "confirmar"


def test_una_herramienta_se_llama_por_el_nombre_que_el_servidor_conoce(sonda):
    # The rename is for the model and the gate, not for the server: the call
    # that leaves is the one the server listed.
    assert sonda["llamada"] == "saludo"
    assert "hola desde el servidor MCP falso dos" in sonda["respuesta_del_servidor"]


def test_un_recurso_tiene_su_propia_accion_de_permiso(sonda):
    assert sonda["recursos"] == ["falso-uno_resource_docs-readme"]
    assert sonda["recurso_nombre"] == "falso-uno_resource_docs-readme"
    # It is a tool of the vendored registry's own family: the gate reads it the
    # same way it reads a tool of that server.
    assert sonda["recurso_mcp"] is True
    assert sonda["recurso_uri"] == "info://docs/readme"
    assert sonda["recurso_ejecutor"] == "info://docs/readme"
    assert sonda["recurso_denegado"] is True
    # A rule naming the tools of that server does not name the resource.
    assert sonda["recurso_con_la_regla_de_su_herramienta"] == "confirmar"
    assert "contenido falso" in sonda["recurso_lee"]


def test_un_recurso_con_credencial_se_deja_fuera(sonda):
    # The credentials rule of the product (`domain.secretos`) applies to a
    # resource as it applies to a prompt or a memory.
    assert sonda["credencial_rechazada"] == "ServidorMcpInvalido"
    assert "credential" in sonda["credencial_motivo"]


def test_la_elicitacion_de_un_servidor_se_pregunta_en_la_bandeja(sonda):
    # The form the server asked for was asked in the ONE tray, with the options
    # the server declared, and the answer went back to the server.
    pedido = sonda["elicitation_pedido"]
    assert pedido.get("opciones") == ["main", "dev"]
    assert str(pedido.get("operacion")).startswith("elige la rama")
    # The message and the label of the field the server described, as the tray
    # asks it: one question per field.
    assert " · " in str(pedido.get("operacion"))
    assert "falso-uno" in str(pedido.get("contexto"))
    vista = sonda["elicitation_vista"]
    assert vista["accion"] == "accept"
    assert vista["dato"] == "dev"


def test_la_sesion_lleva_sus_metadatos(sonda):
    meta = sonda["meta_json"]
    assert meta.get("product") == "multiagentg"
    assert meta.get("server") == "falso-uno"
    assert isinstance(meta.get("session"), str)
    assert meta["session"]


def test_las_instrucciones_del_servidor_llegan_al_prompt(sonda):
    assert sonda["instrucciones_con_texto"] is True
    assert sonda["encabezado_propio"] is True
    assert "falso-uno" in sonda["instrucciones"]


def test_la_unica_fabrica_sigue_siendo_la_que_abre(sonda):
    assert sonda["cliente_del_producto"] is True
    assert sonda["puerta_sigue_envuelta"] is True
    assert sonda["por_la_fabrica_directa"] is True
    # Through the factory on its own the listing is the vendored one: the names
    # are the server's, without the group's renaming and without the resources,
    # which are the provider's work over this same factory. The client that
    # factory built IS the product's.
    assert sonda["nombres_directos"] == ["elegir_rama", "quien_soy", "saludo"]


def test_el_no_de_la_puerta_viaja_y_no_lo_abre_en_silencio(sonda):
    # The depth is installed ON the gate, not in its place: a stdio server
    # nobody has confirmed must raise the gate's own `EjecucionNoAutorizada`
    # —with the confirmation detail in `detalle`— and its command must never
    # run. A per-server isolation that read that NO as "this server could not
    # be opened" answered 200 with no confirmation instead of the 409 the
    # conversation's request owes.
    assert sonda["puerta_no_tragada"] == "EjecucionNoAutorizada"
    assert sonda["puerta_motivo"] in ("requiere_confirmacion", "comando_denegado")
    assert sonda["puerta_fichero"] is False
