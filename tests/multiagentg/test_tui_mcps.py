"""The MCP view of the terminal interface (`mag tui`, P-112, I-12).

The parity audit of 2026-11-12 left row I-12 open because the MCP servers
were configurable from the CLI and from the API but there was no screen:
the machinery of the single writer (`infrastructure/mcp/configuracion.py`)
had no window. What is proven here is that the window is a ROUTE and not a
second surface:

- the list is `GET /api/mcp`, painted with the name, the transport, the
  destination and the auth STRATEGY of each server —never a value of a
  credential, because the route does not publish one;
- connecting one is `POST /api/mcp` and disconnecting it is
  `DELETE /api/mcp/{nombre}`: the writer's own routes, no second door;
- authenticating one is the VENDORED probe (`POST /api/mcp/test`) and the
  vendored OAuth routes, whose state is painted as the word the route
  reports. No second authentication flow is drawn here;
- a server that does not answer leaves the last good list on screen with its
  reason, the discipline the tray already follows.

**What is fake here:** who answers. A minimal HTTP server on 127.0.0.1
answers the routes the view reads and records what the client asked of
them; the app is the real one, run headless and driven with the keys of a
person through textual's Pilot. What is NOT proven is a human on a real
terminal, which this file cannot do, and the vendored probe against a real
MCP server: the probe is asserted through the answer a route gives, never
through a connection of its own.
"""

import asyncio
import inspect
import json
import threading
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import Input, OptionList, RichLog

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.presentation import tui
from multiagentg.presentation.tui import TuiApp

#: A manifest as the route publishes it. `secreto` is NOT a field of the
#: view the route answers: it is carried here to assert that the screen
#: paints the fields it is given and nothing of what a manifest could also
#: carry (a credential, a header, a path).
SERVIDORES: tuple[dict[str, Any], ...] = (
    {
        "nombre": "documentos",
        "destino": "https://mcp.ejemplo.test/mcp",
        "transporte": "http",
        "autorizacion": "oauth2",
        "activo": True,
        "descripcion": "el de los documentos",
        "secreto": "clave-super-secreta",
    },
    {
        "nombre": "traductor",
        "destino": "https://otro.ejemplo.test/sse",
        "transporte": "sse",
        "autorizacion": "bearer",
        "activo": False,
        "secreto": "otra-clave-que-no-se-pinta",
    },
    {
        "nombre": "local",
        "destino": "python -m servidor.mcp --puerto 9001",
        "comando": "python",
        "args": ["-m", "servidor.mcp", "--puerto", "9001"],
        "transporte": "stdio",
        "autorizacion": "none",
        "activo": True,
    },
)


def _servidor(
    servidores: tuple[dict[str, Any], ...],
    *,
    prueba: dict[str, Any] | None = None,
    oauth: dict[str, Any] | None = None,
    estado_oauth: dict[str, Any] | None = None,
) -> tuple[ThreadingHTTPServer, dict[str, Any]]:
    """A loopback server that answers the routes the view reads and records them.

    Every POST reads its body BEFORE answering: the connection is HTTP/1.1
    keep-alive, and answering a POST without consuming its body leaves those
    bytes in the socket, where the next read parses them as a request line
    and aborts the connection instead of delivering the answer
    (`tests/multiagentg/test_tui_cliente.py` keeps the example).
    """
    estado: dict[str, Any] = {
        "servidores": [dict(servidor) for servidor in servidores],
        "prueba": prueba or {"ok": True, "tools": ["leer", "escribir"]},
        "oauth": oauth
        or {
            "ok": True,
            "job_id": "t" * 32,
            "authorization_url": "http://127.0.0.1:9/autoriza",
        },
        "estado_oauth": estado_oauth
        or {"ok": True, "job_id": "t" * 32, "status": "authorizing"},
        "mcp_roto": False,
        "oauth_roto": False,
        # What the view asked of the routes and with what body, so a test
        # asserts the DOOR that was used and not only what ended up on screen.
        # `escritos` carries the POSTs and DELETEs (the doors that write),
        # and `leidas` the GETs: the list is read on every refresh, so a
        # read is recorded apart from a write to keep both assertions honest.
        "escritos": [],
        "leidas": [],
        "cuerpos": {},
    }

    class Sonda(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def _json(self, codigo: int, cuerpo: dict[str, Any]) -> None:
            datos = json.dumps(cuerpo).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)

        def _leer(self) -> dict[str, Any]:
            largo = int(self.headers.get("Content-Length", 0))
            crudo = self.rfile.read(largo) or b"{}"
            return json.loads(crudo)

        def _ruta(self) -> str:
            return self.path.split("?")[0]

        def do_GET(self) -> None:
            ruta = self._ruta()
            estado["leidas"].append(ruta)
            if ruta == "/api/server_info":
                self._json(200, {"version": "0.0.0-prueba"})
            elif ruta == "/api/mcp":
                if estado["mcp_roto"]:
                    self._json(500, {"detail": "el manifiesto no se pudo leer"})
                    return
                self._json(200, {"servidores": estado["servidores"]})
            elif ruta.startswith("/api/mcp/oauth/status/"):
                if estado["oauth_roto"]:
                    self._json(500, {"detail": "el estado no se pudo leer"})
                    return
                self._json(200, estado["estado_oauth"])
            elif ruta == "/api/conversations/search" or (
                ruta.startswith("/api/conversations/")
                and ruta.endswith("/events/search")
            ):
                self._json(200, {"items": []})
            elif ruta == "/api/sesion":
                self._json(200, {})
            elif ruta == "/api/confirmaciones":
                self._json(200, {"pendientes": []})
            else:
                self._json(404, {"detail": "no está"})

        def do_POST(self) -> None:
            cuerpo = self._leer()
            ruta = self._ruta()
            estado["escritos"].append(ruta)
            estado["cuerpos"][ruta] = cuerpo
            if ruta == "/api/mcp":
                servidor = {
                    "nombre": str(cuerpo.get("nombre") or ""),
                    "destino": str(cuerpo.get("url") or "").strip()
                    or " ".join(
                        [str(cuerpo.get("comando") or ""), *(cuerpo.get("args") or [])]
                    ).strip(),
                    "transporte": str(cuerpo.get("transporte") or "http"),
                    "autorizacion": str(cuerpo.get("autorizacion") or "none"),
                    "activo": True,
                }
                estado["servidores"] = [
                    s for s in estado["servidores"] if s["nombre"] != servidor["nombre"]
                ]
                estado["servidores"].append(servidor)
                self._json(200, {"servidor": servidor})
                return
            if ruta == "/api/mcp/test":
                self._json(200, estado["prueba"])
                return
            if ruta == "/api/mcp/oauth/start":
                self._json(200, estado["oauth"])
                return
            self._json(404, {"detail": "no está"})

        def do_DELETE(self) -> None:
            ruta = self._ruta()
            estado["escritos"].append(ruta)
            if ruta.startswith("/api/mcp/"):
                nombre = ruta[len("/api/mcp/") :]
                estado["servidores"] = [
                    s for s in estado["servidores"] if s["nombre"] != nombre
                ]
                self._json(200, {"borrado": {"nombre": nombre}})
                return
            self._json(404, {"detail": "no está"})

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Sonda)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    return servidor, estado


class _Caso:
    """The app, headless, against the fake server, with what it has painted."""

    def __init__(
        self,
        app: TuiApp,
        piloto: Any,
        servidor: ThreadingHTTPServer,
        estado: dict[str, Any],
    ) -> None:
        self.app = app
        self.piloto = piloto
        self.servidor = servidor
        # What the fake server answers and what it has recorded, so a test
        # can break the manifest route and read the calls afterwards.
        self.estado = estado

    # --- What the screen says ----------------------------------------------------

    def lineas_de_mcp(self) -> list[str]:
        """The MCP list, as the strings the widget paints."""
        return [
            str(opcion.prompt)
            for opcion in self.app.query_one("#mcps", OptionList).options
        ]

    def texto(self) -> str:
        """Everything the transcript has on it, as one string."""
        lineas = [
            "".join(segmento.text for segmento in tira)
            for tira in self.app.query_one("#transcripcion", RichLog).lines
        ]
        return "\n".join(lineas)

    def marcador(self) -> str:
        return self.app.query_one("#entrada", Input).placeholder

    # --- What the person does ----------------------------------------------------

    async def elegir(self, indice: int) -> None:
        lista = self.app.query_one("#mcps", OptionList)
        lista.highlighted = indice
        lista.focus()
        await self.piloto.pause()

    async def pulsar(self, *teclas: str) -> None:
        await self.piloto.press(*teclas)
        await self.piloto.pause()

    async def esperar(self, condicion: Any, *, vueltas: int = 40) -> bool:
        for _ in range(vueltas):
            if condicion():
                return True
            await self.piloto.pause(0.05)
        return condicion()


@asynccontextmanager
async def _interfaz(
    servidores: tuple[dict[str, Any], ...] = SERVIDORES, **opciones: Any
):
    """Open the app against the fake server, wait for its first paint and yield."""
    servidor, estado = _servidor(servidores, **opciones)
    base = f"http://127.0.0.1:{servidor.server_address[1]}"
    cliente = tui_client.ClienteTui(base, "t" * 32)
    app = TuiApp(cliente, directorio=".")
    try:
        async with app.run_test(size=(120, 40)) as piloto:
            caso = _Caso(app, piloto, servidor, estado)
            await caso.esperar(lambda: len(app.mcps) == len(servidores))
            yield caso
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.fixture(autouse=True)
def _estado_propio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The state directory of the test, so nothing of the user's is read."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "estado"))


def _correr(caso: Any) -> Any:
    return asyncio.run(caso)


# --- The list is a route, and never a secret ----------------------------------


def test_la_lista_de_servidores_mcp_ensena_nombre_transporte_destino_y_estrategia() -> (
    None
):
    async def paso() -> None:
        async with _interfaz() as caso:
            lineas = caso.lineas_de_mcp()
            assert len(lineas) == len(SERVIDORES)
            unido = "\n".join(lineas)
            for servidor in SERVIDORES:
                assert servidor["nombre"] in unido
                assert servidor["transporte"] in unido
                assert servidor["destino"] in unido
                assert servidor["autorizacion"] in unido
            # The one that is off is painted as off, the way the plugins'
            # list paints what is off (B-33): nobody can check what nobody
            # sees.
            assert any("apagado" in linea for linea in lineas)
            # Nothing of a credential travels on screen, and nothing of what
            # a manifest could also carry next to it.
            assert "clave-super-secreta" not in unido
            assert "otra-clave-que-no-se-pinta" not in unido

    _correr(paso())


def test_el_cuadro_de_mensajes_no_se_convierte_en_un_segundo_sitio_de_configuracion() -> (
    None
):
    """A letter typed in the message box stays in the message (same as 1 to 8)."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.query_one("#entrada", Input).focus()
            await caso.pulsar(*"p")
            assert caso.app.query_one("#entrada", Input).value == "p"
            assert caso.app._linea_pedida == ""

    _correr(paso())


# --- Connecting and disconnecting, through the writer's own routes ------------


def test_el_servidor_elegido_se_desconecta_por_la_ruta_de_borrado() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(1)
            await caso.pulsar("x")
            escritos = caso.estado["escritos"]
            assert "/api/mcp/traductor" in escritos
            assert all(
                ruta != "/api/mcp"
                for ruta in escritos
                if ruta.startswith("/api/mcp/") and not ruta.startswith("/api/mcp/test")
            )
            await caso.esperar(lambda: len(caso.lineas_de_mcp()) == len(SERVIDORES) - 1)
            lineas = caso.lineas_de_mcp()
            assert not any("traductor" in linea for linea in lineas)
            assert "desconectado: traductor" in caso.texto()

    _correr(paso())


def test_un_servidor_se_conecta_por_la_ruta_de_escritura() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            await caso.pulsar("a")
            # The box was taken to type the new server: it says so, and the
            # message box is still the message box afterwards.
            assert caso.app._linea_pedida == "agregar"
            assert "Servidor MCP" in caso.marcador()
            await caso.pulsar(
                *"calendario https://cal.ejemplo.test/mcp oauth2", "enter"
            )
            assert caso.app._linea_pedida == ""
            assert caso.marcador().startswith("Escribe un mensaje")
            escritos = caso.estado["escritos"]
            assert "/api/mcp" in escritos
            cuerpo = caso.estado["cuerpos"]["/api/mcp"]
            assert cuerpo["nombre"] == "calendario"
            assert cuerpo["url"] == "https://cal.ejemplo.test/mcp"
            assert cuerpo["autorizacion"] == "oauth2"
            await caso.esperar(lambda: len(caso.lineas_de_mcp()) == len(SERVIDORES) + 1)
            assert any("calendario" in linea for linea in caso.lineas_de_mcp())

    _correr(paso())


def test_un_enter_tras_enviar_un_mcp_no_lo_filtra_al_modelo() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            await caso.pulsar("a")
            await caso.pulsar(
                *"calendario https://cal.ejemplo.test/mcp oauth2", "enter"
            )
            caso.app.abierta = "conv-1"

            await caso.pulsar("enter")

            assert not any(
                ruta == "/api/conversations/conv-1/events"
                for ruta in caso.estado["escritos"]
            )
            assert caso.app.query_one("#entrada", Input).value == ""

    _correr(paso())


def test_una_linea_incompleta_no_escribe_nada() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            await caso.pulsar("a")
            await caso.pulsar(*"solamente-el-nombre", "enter")
            escritos = caso.estado["escritos"]
            assert "/api/mcp" not in escritos
            assert "no se pudo conectar" in caso.texto()
            assert caso.app._linea_pedida == ""
            # A message box that was taken and given back: it is the message
            # box again, so a stray letter cannot leave it stuck here.
            assert caso.marcador().startswith("Escribe un mensaje")

    _correr(paso())


@pytest.mark.parametrize("comando", [r"C:\tools\srv.exe", "/opt/mcp server/srv"])
def test_el_cuerpo_stdio_conserva_el_comando_y_los_args_estructurados(
    comando: str,
) -> None:
    args = ["--say", "two words", 'una "comilla"']
    servidor = {
        "nombre": "local",
        "destino": " ".join([comando, *args]),
        "comando": comando,
        "args": args,
        "transporte": "stdio",
    }

    cuerpo = tui._cuerpo_de_prueba(servidor)

    assert cuerpo["server"] == {
        "type": "stdio",
        "command": comando,
        "args": args,
    }


@pytest.mark.parametrize(
    ("windows", "destino", "comando"),
    [
        (True, r'C:\tools\srv.exe --say "two words"', r"C:\tools\srv.exe"),
        (False, '/opt/mcp/srv --say "two words"', "/opt/mcp/srv"),
    ],
)
def test_el_fallback_stdio_respeta_la_plataforma(
    windows: bool, destino: str, comando: str
) -> None:
    assert tui._dividir_destino(destino, windows=windows) == [
        comando,
        "--say",
        "two words",
    ]


@pytest.mark.parametrize("windows", [True, False])
def test_el_fallback_stdio_rechaza_comillas_sin_cerrar(windows: bool) -> None:
    with pytest.raises(ValueError, match="comillas"):
        tui._dividir_destino('python --bad "quote', windows=windows)


@pytest.mark.parametrize("metodo", ["_probar_mcp", "_oauth_mcp"])
def test_un_stdio_mal_escrito_se_informa_sin_tumbar_la_accion(metodo: str) -> None:
    async def paso() -> None:
        servidor = {
            "nombre": "roto",
            "destino": 'python --bad "quote',
            "transporte": "stdio",
            "autorizacion": "none",
            "activo": True,
        }
        async with _interfaz((servidor,)) as caso:
            await caso.elegir(0)

            await getattr(caso.app, metodo)()

            assert "comillas" in caso.texto()
            assert caso.app.is_running

    _correr(paso())


# --- Authenticating, with the vendored routes ---------------------------------


def test_la_prueba_vendida_se_pinta_y_un_fallo_deja_la_lista() -> None:
    async def paso() -> None:
        async with _interfaz(
            prueba={"ok": True, "tools": ["leer", "escribir"]}
        ) as caso:
            await caso.elegir(0)
            await caso.pulsar("p")
            escritos = caso.estado["escritos"]
            assert "/api/mcp/test" in escritos
            assert "/api/mcp" not in escritos
            texto = caso.texto()
            assert "prueba de documentos" in texto
            assert "leer, escribir" in texto
            assert len(caso.lineas_de_mcp()) == len(SERVIDORES)

    _correr(paso())


def test_una_prueba_que_falla_pinta_su_motivo_y_no_toca_la_lista() -> None:
    async def paso() -> None:
        async with _interfaz(
            prueba={
                "ok": False,
                "error": "no se pudo conectar con el servidor",
                "error_kind": "connection",
            }
        ) as caso:
            await caso.elegir(0)
            await caso.pulsar("p")
            texto = caso.texto()
            assert "prueba de documentos falló" in texto
            assert "connection" in texto
            assert "no se pudo conectar" in texto
            assert len(caso.lineas_de_mcp()) == len(SERVIDORES)
            assert "documentos" in "\n".join(caso.lineas_de_mcp())

    _correr(paso())


def test_el_estado_de_oauth_se_pinta_como_el_estado_que_da_la_ruta() -> None:
    async def paso() -> None:
        async with _interfaz(
            estado_oauth={
                "ok": True,
                "job_id": "t" * 32,
                "status": "authorizing",
                "authorization_url": "http://127.0.0.1:9/autoriza",
            }
        ) as caso:
            await caso.elegir(0)
            await caso.pulsar("o")
            escritos = caso.estado["escritos"]
            assert "/api/mcp/oauth/start" in escritos
            # The state is READ from the vendored status route, and the read
            # is what this surface does: it does not walk the exchange.
            assert "/api/mcp/oauth/status/" + "t" * 32 in caso.estado["leidas"]
            texto = caso.texto()
            # The state is the vendored route's word, painted as that word:
            # there is no second flow that decides what it means.
            assert "OAuth de documentos: authorizing" in texto
            assert "abre http://127.0.0.1:9/autoriza" in texto
            assert "oauth_state" not in texto
            # The list is untouched by authenticating.
            assert len(caso.lineas_de_mcp()) == len(SERVIDORES)

    _correr(paso())


def test_un_trabajo_de_oauth_no_se_reutiliza_para_otro_servidor() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            await caso.pulsar("o")
            caso.estado["oauth"] = {
                "ok": True,
                "job_id": "u" * 32,
                "authorization_url": "http://127.0.0.1:9/otra",
            }
            caso.estado["estado_oauth"] = {
                "ok": True,
                "job_id": "u" * 32,
                "status": "authorizing",
            }

            await caso.elegir(1)
            await caso.pulsar("o")

            assert caso.estado["escritos"].count("/api/mcp/oauth/start") == 2
            assert "/api/mcp/oauth/status/" + "u" * 32 in caso.estado["leidas"]
            assert "OAuth de traductor: authorizing" in caso.texto()

    _correr(paso())


@pytest.mark.parametrize("terminal", ["succeeded", "failed"])
def test_un_trabajo_de_oauth_terminal_se_olvida(terminal: str) -> None:
    async def paso() -> None:
        async with _interfaz(
            estado_oauth={
                "ok": terminal == "succeeded",
                "job_id": "t" * 32,
                "status": terminal,
            }
        ) as caso:
            await caso.elegir(0)
            await caso.pulsar("o")
            caso.estado["oauth"] = {
                "ok": True,
                "job_id": "u" * 32,
                "authorization_url": "http://127.0.0.1:9/otra",
            }
            caso.estado["estado_oauth"] = {
                "ok": True,
                "job_id": "u" * 32,
                "status": "authorizing",
            }

            await caso.pulsar("o")

            assert caso.estado["escritos"].count("/api/mcp/oauth/start") == 2
            assert "/api/mcp/oauth/status/" + "u" * 32 in caso.estado["leidas"]

    _correr(paso())


def test_un_error_al_leer_oauth_permite_empezar_un_trabajo_nuevo() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            await caso.pulsar("o")
            caso.estado["oauth_roto"] = True
            await caso.pulsar("o")
            caso.estado["oauth_roto"] = False
            caso.estado["oauth"] = {
                "ok": True,
                "job_id": "u" * 32,
                "authorization_url": "http://127.0.0.1:9/otra",
            }
            caso.estado["estado_oauth"] = {
                "ok": True,
                "job_id": "u" * 32,
                "status": "authorizing",
            }

            await caso.pulsar("o")

            assert caso.estado["escritos"].count("/api/mcp/oauth/start") == 2
            assert "/api/mcp/oauth/status/" + "u" * 32 in caso.estado["leidas"]

    _correr(paso())


def test_cancelar_la_lectura_de_oauth_olvida_el_trabajo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            caso.app._tarea_oauth = "t" * 32
            caso.app._oauth_servidor = "documentos"

            def cancelar(tarea: str) -> dict[str, Any]:
                raise asyncio.CancelledError

            monkeypatch.setattr(caso.app.cliente, "estado_oauth_mcp", cancelar)
            with pytest.raises(asyncio.CancelledError):
                await caso.app._oauth_mcp()

            assert caso.app._tarea_oauth == ""
            assert caso.app._oauth_servidor == ""

    _correr(paso())


# --- A server that does not answer ---------------------------------------------


def test_un_manifiesto_que_no_contesta_deja_la_lista_con_su_motivo() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            antes = caso.lineas_de_mcp()
            caso.estado["mcp_roto"] = True
            await caso.pulsar("ctrl+r")
            await caso.esperar(
                lambda: "no se pudo leer la lista de servidores MCP" in caso.texto()
            )
            assert caso.lineas_de_mcp() == antes
            assert "clave-super-secreta" not in caso.texto()

    _correr(paso())


def test_un_servidor_caido_deja_la_lista_y_no_pinta_ninguna_ruta_del_estado() -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            antes = caso.lineas_de_mcp()
            caso.servidor.shutdown()
            caso.servidor.server_close()
            await caso.pulsar("ctrl+r")
            await caso.esperar(lambda: "no contesta" in caso.texto())
            assert caso.lineas_de_mcp() == antes
            texto = caso.texto()
            assert "clave-super-secreta" not in texto
            assert "MULTIAGENTG_HOME" not in texto
            assert str(Path.cwd()) not in texto

    _correr(paso())


# --- The MCP line goes first (spec 017) ----------------------------------------


@pytest.mark.parametrize("comando", ["/undo", "/redo"])
def test_un_comando_de_historial_mientras_se_escribe_un_mcp_no_se_intercepta(
    comando: str,
) -> None:
    """While the box takes an MCP line, the MCP branch handles every input.

    The history command is not a history command there: it is the line being
    typed for `POST /api/mcp`, and it ends as a reported input error, never as
    a call to the undo or redo route.
    """

    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)
            await caso.pulsar("a")
            await caso.pulsar(*comando, "enter")

            escritos = caso.estado["escritos"]
            assert "/api/deshacer/deshacer" not in escritos
            assert "/api/deshacer/rehacer" not in escritos
            # The MCP branch handled it and gave the box back.
            assert caso.app._linea_pedida == ""
            assert caso.marcador().startswith("Escribe un mensaje")
            assert "no se pudo conectar" in caso.texto()

    _correr(paso())


# --- Worker ownership at shutdown ----------------------------------------------


@pytest.mark.parametrize(
    ("accion", "argumentos"),
    [
        ("action_refrescar", ()),
        ("action_probar_mcp", ()),
        ("action_aprobar", ()),
        ("action_opcion", ("2",)),
    ],
)
def test_el_worker_recibe_la_funcion_que_debe_esperar(
    accion: str,
    argumentos: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Textual owns a coroutine function; a prebuilt coroutine can be orphaned."""
    app = TuiApp(tui_client.ClienteTui("http://127.0.0.1:9", "t" * 32))
    trabajos = []

    def capturar(trabajo: Any, **opciones: Any) -> None:
        trabajos.append(trabajo)

    monkeypatch.setattr(app, "run_worker", capturar)
    getattr(app, accion)(*argumentos)

    [trabajo] = trabajos
    if inspect.iscoroutine(trabajo):
        # Keep the old implementation's failed assertion from leaking a warning
        # of its own: the assertion below is the regression receipt.
        trabajo.close()
    assert inspect.iscoroutinefunction(trabajo)


# --- The keys, on the record ---------------------------------------------------


def test_las_teclas_de_los_servidores_mcp_estan_en_la_interfaz() -> None:
    """The keys are the app's own declaration, not what a screen happens to do.

    It is the only test of this file that needs no server: the bindings are
    read from the class, so what is proven is what the app PROMISES —which
    is where a priority key would break the message box.
    """
    acciones = [
        accion
        for binding in TuiApp.BINDINGS
        for accion in [binding.action]
        if "mcp" in accion
    ]
    assert acciones == [
        "probar_mcp",
        "oauth_mcp",
        "quitar_mcp",
        "conectar_mcp",
        "cancelar_mcp",
    ]
    # The MCP keys do NOT go with priority: a letter typed in the
    # message box is part of the message, exactly like the numbers of
    # a question.
    for binding in TuiApp.BINDINGS:
        if "mcp" in binding.action:
            assert binding.priority is False


@pytest.mark.parametrize(
    "despues",
    ["action_probar_mcp", "action_oauth_mcp", "action_quitar_mcp", "otra_linea"],
)
def test_la_linea_tecleada_no_la_cancela_la_tecla_que_llega_detras(
    despues: str,
) -> None:
    """Keys that pile up are handled before the worker of the line had a turn,
    and the actions of the list are an exclusive group."""

    async def paso() -> None:
        async with _interfaz() as caso:
            await caso.elegir(0)

            def teclear(linea: str) -> None:
                caso.app.action_conectar_mcp()
                entrada = caso.app.query_one("#entrada", Input)
                caso.app.on_input_submitted(Input.Submitted(entrada, linea))

            teclear("calendario https://cal.ejemplo.test/mcp oauth2")
            if despues == "otra_linea":
                teclear("correo https://correo.ejemplo.test/mcp none")
            else:
                getattr(caso.app, despues)()

            conectados = {"calendario"}
            if despues == "otra_linea":
                conectados.add("correo")
            await caso.esperar(
                lambda: conectados <= {s["nombre"] for s in caso.estado["servidores"]}
            )
            assert conectados <= {s["nombre"] for s in caso.estado["servidores"]}

    _correr(paso())
