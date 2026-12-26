"""The terminal client of the agent server, without the canvas (P-112).

Four things are proven here, all of them on the decision the client owns:

- **Only loopback.** The destination is admitted or refused before any socket
  exists, with the same decision the server's own middleware makes
  (`security.host_allowed`): a LAN address, a remote name, another scheme or a
  wildcard never reaches the network.
- **The session key is read, never written.** It comes out of the environment
  and leaves it as it is read, and no message of this module can carry it:
  the error says which variable is missing, never its value.
- **The transcript is the server's.** The events become messages only in the
  shape the server writes them, and an action of the agent is not a message.
- **The question of the agent is one more entry of the tray (P-123).** It
   arrives with its `opciones` and it is answered through the tray's own
   route with the option in the body: no second mechanism, and no approval
   without a choice.

The last tests still open a socket: a minimal HTTP server on 127.0.0.1 that
records what the client sent, which is how the two headers, the refusal to
put the key anywhere but a header and the option of a question are checked.
Everything else here is pure.
"""

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from multiagentg.infrastructure.agent_server import tui_client
from tests.multiagentg.plazos import PLAZO_HOLGADO_S

# --- Only loopback ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "esperado"),
    [
        ("http://127.0.0.1:8082", "http://127.0.0.1:8082"),
        ("http://127.0.0.1", "http://127.0.0.1"),
        ("http://localhost:9999", "http://localhost:9999"),
        ("http://[::1]:8082", "http://[::1]:8082"),
        ("  http://127.0.0.1:8082/  ", "http://127.0.0.1:8082"),
    ],
)
def test_una_direccion_de_loopback_se_admite(url, esperado):
    assert tui_client.asegurar_loopback(url) == esperado


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://192.168.1.10:8082",
        "http://servidor.del.usuario:8082",
        "http://0.0.0.0:8082",
        "https://127.0.0.1:8082",
        "ftp://127.0.0.1",
        "file:///etc/passwd",
        "http://usuario:clave@127.0.0.1:8082",
        "no-es-una-url",
    ],
)
def test_una_direccion_que_no_es_de_loopback_se_rechaza(url):
    # The refusal happens before any socket: it is a ValueError of this
    # module, not a connection error.
    with pytest.raises(ValueError):
        tui_client.asegurar_loopback(url)


def test_el_cliente_no_se_construye_contra_otro_host():
    with pytest.raises(ValueError):
        tui_client.ClienteTui("http://servidor.remoto:8082", "t" * 32)


# --- The key is read, never written ----------------------------------------------


def test_la_clave_se_lee_del_entorno_y_sale_de_el():
    entorno = {"MAG_AUTH_TOKEN": "clave-de-la-prueba", "OTRA": "x"}
    clave = tui_client.token_de_entorno(entorno)
    assert clave == "clave-de-la-prueba"
    # Sale del entorno: nada que este proceso lance después la hereda.
    assert "MAG_AUTH_TOKEN" not in entorno
    assert entorno == {"OTRA": "x"}


def test_sin_clave_se_dice_que_falta_y_nunca_el_valor():
    with pytest.raises(tui_client.SinToken) as exc:
        tui_client.token_de_entorno({})
    mensaje = str(exc.value)
    assert "MAG_AUTH_TOKEN" in mensaje
    assert "canal privado" in mensaje
    # El mensaje nunca puede llevar el valor: no lo tenemos ni lo inventamos.
    assert "clave-de" not in mensaje


def test_una_clave_vacia_no_sirve():
    with pytest.raises(tui_client.SinToken):
        tui_client.token_de_entorno({"MAG_AUTH_TOKEN": "   "})


# --- The transcript is the server's -----------------------------------------------


def _evento(rol: str, texto: str, kind: str = "MessageEvent") -> dict:
    return {
        "kind": kind,
        "llm_message": {"role": rol, "content": [{"type": "text", "text": texto}]},
    }


def test_los_mensajes_de_la_transcripcion_salen_de_los_eventos():
    eventos = [
        {"kind": "ActionEvent", "tool_name": "terminal"},
        _evento("user", "lista src/"),
        _evento("system", "instrucción que no es del usuario ni del agente"),
        _evento("assistant", "listado"),
        _evento("assistant", "   "),
        {"kind": "MessageEvent", "llm_message": {"role": "user", "content": "texto"}},
    ]
    assert tui_client.mensajes_de_eventos(eventos) == [
        {"role": "user", "text": "lista src/"},
        {"role": "assistant", "text": "listado"},
    ]


def test_un_mensaje_con_varios_bloques_se_junta():
    evento = {
        "kind": "MessageEvent",
        "llm_message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "uno"},
                {"type": "image_url", "image_url": {"url": "x"}},
                {"type": "text", "text": "dos"},
            ],
        },
    }
    assert tui_client.mensajes_de_eventos([evento]) == [
        {"role": "assistant", "text": "unodos"}
    ]


# --- What the client puts on the wire ---------------------------------------------


def test_el_cliente_manda_las_dos_cabeceras_y_nada_mas():
    """The two headers the server admits, the key in neither a URL nor a body.

    The vendored routes authenticate with `X-Session-API-Key` (the canvas's
    own convention) and our own with `Authorization: Bearer`; both carry the
    same session key, so the client sends the two and never has to know which
    family a route belongs to.
    """
    vistos: dict[str, object] = {}

    class Sonda(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self):
            vistos["ruta"] = self.path
            vistos["clave"] = self.headers.get("x-session-api-key")
            vistos["bearer"] = self.headers.get("authorization")
            vistos["origin"] = self.headers.get("origin")
            vistos["cookie"] = self.headers.get("cookie")
            cuerpo = json.dumps({"title": "MultiAgentG Agent Server"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Sonda)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente:
            info = cliente.informacion()
        assert info["title"] == "MultiAgentG Agent Server"
        assert vistos["ruta"] == "/api/server_info"
        assert vistos["clave"] == "clave-de-la-prueba"
        assert vistos["bearer"] == "Bearer clave-de-la-prueba"
        # Sin cookies de sesión propias y sin Origin: el loopback y la clave
        # son la autenticación, como en el canvas.
        assert vistos["origin"] is None
        assert vistos["cookie"] is None
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_un_error_del_servidor_llega_como_error_con_su_detalle():
    class Rechaza(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self):
            cuerpo = json.dumps({"detail": "comando_denegado"}).encode()
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Rechaza)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with (
            tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente,
            pytest.raises(tui_client.ErrorTui) as exc,
        ):
            cliente.informacion()
        assert exc.value.status_code == 403
        assert "comando_denegado" in exc.value.detalle
    finally:
        servidor.shutdown()
        servidor.server_close()


# --- The question of the agent (P-123) ------------------------------------------


class _BandejaConPregunta(BaseHTTPRequestHandler):
    """A server with ONE question in the tray, which answers are recorded."""

    vistos: ClassVar[dict[str, object]] = {}

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _json(self, codigo: int, cuerpo: dict) -> None:
        datos = json.dumps(cuerpo).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if self.path.startswith("/api/confirmaciones"):
            self._json(
                200,
                {
                    "pendientes": [
                        {
                            "id": "p" * 32,
                            "origen": "pregunta",
                            "operacion": "¿Seguimos con el plan A o con el B?",
                            "opciones": ["plan A", "plan B"],
                            "caduca_en_s": 300,
                            "confirmar": {
                                "metodo": "POST",
                                "ruta": "/api/confirmaciones/" + "p" * 32,
                            },
                        }
                    ]
                },
            )
        else:
            self._json(404, {"detail": "no está"})

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        crudo = self.rfile.read(largo) or b"{}"
        type(self).vistos["ruta"] = self.path
        type(self).vistos["cuerpo"] = json.loads(crudo)
        type(self).vistos["clave"] = self.headers.get("x-session-api-key")
        self._json(200, {"respondida": True, "opcion": "plan B"})


def test_la_pregunta_se_ve_en_la_bandeja_con_sus_opciones():
    class Bandeja(_BandejaConPregunta):
        vistos: ClassVar[dict[str, object]] = {}

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Bandeja)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente:
            pendientes = cliente.bandeja()
        assert len(pendientes) == 1
        assert pendientes[0]["origen"] == "pregunta"
        assert pendientes[0]["opciones"] == ["plan A", "plan B"]
        assert "opciones" in pendientes[0]
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_la_pregunta_se_responde_con_la_opcion_elegida_y_nada_mas():
    class Bandeja(_BandejaConPregunta):
        vistos: ClassVar[dict[str, object]] = {}

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Bandeja)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente:
            cliente.responder_pregunta("p" * 32, "plan B")
        # The ONE route of the tray, with the option in the body: no second
        # mechanism, and no `accept` —approving without choosing is not an
        # answer (P-123).
        assert Bandeja.vistos["ruta"] == "/api/confirmaciones/" + "p" * 32
        assert Bandeja.vistos["cuerpo"] == {"opcion": "plan B"}
        assert Bandeja.vistos["clave"] == "clave-de-la-prueba"
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_una_pregunta_sin_opcion_la_rechaza_el_servidor_y_llega_como_error():
    class Rechaza(_BandejaConPregunta):
        vistos: ClassVar[dict[str, object]] = {}

        def do_POST(self):
            # The body is read before the answer, as the base handler does: the
            # connection is HTTP/1.1 keep-alive, and answering a POST without
            # consuming its body leaves those bytes in the socket, where the
            # next read parses them as a request line and aborts the connection
            # (`WinError 10053`) instead of delivering the 400 the client is
            # waiting for. The client is allowed to pool the connection, so an
            # unread body is a race and not a detail: under load it is the
            # difference between the 400 this test asserts and a transport error.
            largo = int(self.headers.get("Content-Length", 0))
            crudo = self.rfile.read(largo) or b"{}"
            type(self).vistos["cuerpo"] = json.loads(crudo)
            self._json(
                400, {"detail": "una pregunta se responde con una de sus opciones"}
            )

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Rechaza)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with (
            tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente,
            pytest.raises(tui_client.ErrorTui) as exc,
        ):
            cliente.responder_pregunta("p" * 32, "")
        assert exc.value.status_code == 400
        assert "opciones" in exc.value.detalle
    finally:
        servidor.shutdown()
        servidor.server_close()


# --- Undo and redo: the history routes (spec 017) --------------------------------
#
# The wrappers are two ordinary routes of the same server: the exact path, the
# conversation in the JSON body (never a query parameter) and nothing else.
# What they add is the SUCCESS contract: a 2xx is returned only when it carries
# the shape the product promised, and a malformed one is the fixed
# `invalid history response`, with no value of the body in its detail.

_RESPUESTA_DE_HISTORIAL: dict[str, Any] = {
    "sentido": "deshacer",
    "paso": {
        "id": "paso-1",
        "etiqueta": "editor a.txt",
        "rutas": ["a.txt"],
        "pre": "guardado-antes",
        "post": "guardado-despues",
        "estado": "deshecho",
    },
    "resguardo": "stash@{0}",
    "aviso": "the state that was there is kept in the stash: stash@{0}",
    "punto": 2,
    "limite": 25,
}


@contextmanager
def _historial():
    """A loopback server that answers the history routes and records the request."""
    servidor, estado = _servidor_historial()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente:
            yield cliente, estado
    finally:
        servidor.shutdown()
        servidor.server_close()


def _servidor_historial() -> tuple[ThreadingHTTPServer, dict[str, Any]]:
    estado: dict[str, Any] = {
        "codigo": 200,
        "cuerpo": json.dumps(_RESPUESTA_DE_HISTORIAL).encode(),
        "vistos": {},
    }

    class Sonda(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self):
            largo = int(self.headers.get("Content-Length", 0))
            crudo = self.rfile.read(largo) or b"{}"
            vistos = estado["vistos"]
            vistos["ruta"] = self.path
            vistos["cuerpo"] = json.loads(crudo)
            vistos["clave"] = self.headers.get("x-session-api-key")
            vistos["bearer"] = self.headers.get("authorization")
            datos = estado["cuerpo"]
            self.send_response(estado["codigo"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Sonda)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    return servidor, estado


@pytest.mark.parametrize(
    ("metodo", "ruta", "sentido"),
    [
        ("deshacer", "/api/deshacer/deshacer", "deshacer"),
        ("rehacer", "/api/deshacer/rehacer", "rehacer"),
    ],
)
def test_el_historial_usa_su_ruta_exacta_con_la_conversacion_en_el_cuerpo(
    metodo: str, ruta: str, sentido: str
) -> None:
    with _historial() as (cliente, estado):
        estado["cuerpo"] = json.dumps(
            {**_RESPUESTA_DE_HISTORIAL, "sentido": sentido}
        ).encode()
        respuesta = getattr(cliente, metodo)("conv-1")
    assert respuesta["sentido"] == sentido
    vistos = estado["vistos"]
    # The route exactly: no query parameter carrying the conversation.
    assert vistos["ruta"] == ruta
    assert vistos["cuerpo"] == {"conversation": "conv-1"}
    # The two headers the server admits, both with the same session key.
    assert vistos["clave"] == "clave-de-la-prueba"
    assert vistos["bearer"] == "Bearer clave-de-la-prueba"


def test_el_historial_no_usa_el_proxy_del_entorno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`trust_env=False`: a proxy in the environment is not a destination here."""
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    with _historial() as (cliente, estado):
        respuesta = cliente.deshacer("conv-1")
    assert respuesta["punto"] == 2
    assert estado["vistos"]["ruta"] == "/api/deshacer/deshacer"


def test_el_tiempo_de_espera_del_cliente_es_finito() -> None:
    import inspect

    defecto = inspect.signature(tui_client.ClienteTui).parameters["timeout_s"].default
    assert defecto == 15.0
    # The default is not a wish: the constructed client carries that value on
    # every phase of the request (connect, read, write, pool), so a call that
    # forgets its timeout waits that finite time and never forever.
    cliente = tui_client.ClienteTui("http://127.0.0.1:9", "t" * 32)
    try:
        tiempo = cliente._cliente.timeout
    finally:
        cliente.close()
    assert tiempo.connect == 15.0
    assert tiempo.read == 15.0
    assert tiempo.write == 15.0
    assert tiempo.pool == 15.0


def _sin(campo: str) -> dict[str, Any]:
    datos = dict(_RESPUESTA_DE_HISTORIAL)
    datos.pop(campo)
    return datos


def _con(campo: str, valor: Any) -> dict[str, Any]:
    return {**_RESPUESTA_DE_HISTORIAL, campo: valor}


@pytest.mark.parametrize(
    "cuerpo",
    [
        pytest.param(b"", id="empty-2xx"),
        pytest.param(b"{esto no es json", id="invalid-json"),
        pytest.param(b'["una", "lista"]', id="non-dict"),
        pytest.param(b'"un texto"', id="non-dict-text"),
        pytest.param(_sin("sentido"), id="missing-sentido"),
        pytest.param(_con("sentido", "rehacer"), id="wrong-sentido"),
        pytest.param(_con("sentido", 7), id="non-string-sentido"),
        pytest.param(_sin("paso"), id="missing-paso"),
        pytest.param(_con("paso", "no-es-un-dict"), id="non-dict-paso"),
        pytest.param(_con("paso", None), id="null-paso"),
        pytest.param(_con("paso", {"estado": "deshecho"}), id="missing-paso-id"),
        pytest.param(_con("paso", {"id": 7}), id="non-string-paso-id"),
        pytest.param(_sin("punto"), id="missing-punto"),
        pytest.param(_con("punto", "2"), id="non-integer-punto"),
        pytest.param(_con("punto", True), id="bool-punto"),
        pytest.param(_sin("limite"), id="missing-limite"),
        pytest.param(_con("limite", "25"), id="non-integer-limite"),
        pytest.param(_con("limite", False), id="bool-limite"),
        pytest.param(_sin("resguardo"), id="missing-resguardo"),
        pytest.param(_con("resguardo", 0), id="non-string-resguardo"),
        pytest.param(_sin("aviso"), id="missing-aviso"),
        pytest.param(_con("aviso", ["lista"]), id="non-string-aviso"),
    ],
)
def test_una_respuesta_2xx_malformada_es_el_error_fijo(cuerpo: Any) -> None:
    with _historial() as (cliente, estado):
        estado["cuerpo"] = (
            cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
        )
        with pytest.raises(tui_client.ErrorTui) as exc:
            cliente.deshacer("conv-1")
    assert exc.value.status_code == 0
    assert exc.value.detalle == "invalid history response"
    # No body and no decoded value of it in the detail.
    for sentinela in ("paso-1", "stash@{0}", "guardado-antes", "sentido-inventado"):
        assert sentinela not in exc.value.detalle


def test_una_respuesta_valida_vuelve_tal_cual_con_los_campos_extra() -> None:
    """Extra fields are ignored by whoever renders them, never re-invented here."""
    completa = {
        **_RESPUESTA_DE_HISTORIAL,
        "campo-extra": "no se pinta",
        "paso": {**_RESPUESTA_DE_HISTORIAL["paso"], "campo-extra-del-paso": "tampoco"},
    }
    with _historial() as (cliente, estado):
        estado["cuerpo"] = json.dumps(completa).encode()
        respuesta = cliente.deshacer("conv-1")
    assert respuesta == completa


@pytest.mark.parametrize("codigo", [400, 401, 404, 409, 500])
def test_un_error_http_del_historial_llega_con_su_estado_y_detalle(codigo: int) -> None:
    with _historial() as (cliente, estado):
        estado["codigo"] = codigo
        estado["cuerpo"] = json.dumps({"detail": f"motivo {codigo}"}).encode()
        with pytest.raises(tui_client.ErrorTui) as exc:
            cliente.rehacer("conv-1")
    assert exc.value.status_code == codigo
    assert exc.value.detalle == f"motivo {codigo}"


def test_un_fallo_de_transporte_del_historial_no_lleva_la_clave() -> None:
    servidor, _estado = _servidor_historial()
    base = f"http://127.0.0.1:{servidor.server_address[1]}"
    servidor.shutdown()
    servidor.server_close()
    with (
        tui_client.ClienteTui(base, "clave-de-la-prueba") as cliente,
        pytest.raises(tui_client.ErrorTui) as exc,
    ):
        cliente.deshacer("conv-1")
    assert exc.value.status_code == 0
    assert "/api/deshacer/deshacer" in exc.value.detalle
    assert "clave-de-la-prueba" not in exc.value.detalle


# --- The routes that build the agent ----------------------------------------------


def test_crear_y_enviar_esperan_a_que_el_servidor_monte_el_agente() -> None:
    """Both routes answer once the server has built the agent's tools.

    On Windows that is git and a PowerShell session, which on a loaded machine
    takes longer than the time of the ordinary routes: the terminal said the
    conversation could not be created while the server was creating it. What is
    measured is the time each request is given, not how long one takes.
    """
    plazos_dados: list[tuple[str, float]] = []

    def anotar(peticion: httpx.Request) -> None:
        plazos_dados.append((peticion.method, peticion.extensions["timeout"]["read"]))

    class Lento(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def _contestar(self, datos: dict[str, Any]) -> None:
            cuerpo = json.dumps(datos).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            self._contestar({"active_agent_profile_id": "perfil-1"})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self._contestar({"id": "conv-1"})

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Lento)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(
            base, "clave-de-la-prueba", timeout_s=PLAZO_HOLGADO_S
        ) as cliente:
            cliente._cliente.event_hooks = {"request": [anotar]}
            assert cliente.crear("repo") == "conv-1"
            cliente.enviar("conv-1", "hola")
    finally:
        servidor.shutdown()
        servidor.server_close()
    montaje = tui_client.PLAZO_MONTAJE_S
    assert montaje > PLAZO_HOLGADO_S
    assert plazos_dados == [
        ("GET", PLAZO_HOLGADO_S),
        ("POST", montaje),
        ("POST", montaje),
    ]


def test_las_acciones_pendientes_son_las_que_nada_ha_contestado() -> None:
    """Read newest first, where the pending ones are: an observation, a
    rejection or an error of the agent answers the action it names."""
    pedidas: list[str] = []
    eventos = [
        {
            "kind": "ActionEvent",
            "id": "a4",
            "tool_name": "terminal",
            "tool_call_id": "t4",
            "action": {},
        },
        {"kind": "AgentErrorEvent", "id": "e3", "tool_call_id": "t3"},
        {
            "kind": "ActionEvent",
            "id": "a3",
            "tool_name": "terminal",
            "tool_call_id": "t3",
            "action": {},
        },
        {"kind": "UserRejectObservation", "id": "r2", "action_id": "a2"},
        {
            "kind": "ActionEvent",
            "id": "a2",
            "tool_name": "terminal",
            "tool_call_id": "t2",
            "action": {},
        },
        {"kind": "ObservationEvent", "id": "o1", "action_id": "a1"},
        {
            "kind": "ActionEvent",
            "id": "a1",
            "tool_name": "terminal",
            "tool_call_id": "t1",
            "action": {},
        },
        # One the agent could not make valid never waits for anybody.
        {
            "kind": "ActionEvent",
            "id": "a0",
            "tool_name": "terminal",
            "tool_call_id": "t0",
            "action": None,
        },
    ]

    class Historial(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self):
            pedidas.append(self.path)
            cuerpo = json.dumps({"items": eventos}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Historial)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(
            base, "clave-de-la-prueba", timeout_s=PLAZO_HOLGADO_S
        ) as cliente:
            [pendiente] = cliente.acciones_pendientes("conv-1")
            assert (pendiente.id, pendiente.herramienta) == ("a4", "terminal")
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert pedidas == [
        "/api/conversations/conv-1/events/search?limit=100&sort_order=TIMESTAMP_DESC"
    ]


# --- The events, however many there are --------------------------------------------


@contextmanager
def _historial_paginado(eventos: list[dict[str, Any]], respuesta: Any = None):
    """The events route as the server pages it: oldest or newest first, from
    `page_id` on, at most `limit`, and the id the next page starts at."""
    pedidas: list[dict[str, str]] = []

    class Paginas(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self):
            consulta = dict(parse_qsl(urlsplit(self.path).query))
            pedidas.append(consulta)
            orden = list(eventos)
            if consulta.get("sort_order") == "TIMESTAMP_DESC":
                orden.reverse()
            ids = [e["id"] for e in orden]
            desde = ids.index(consulta["page_id"]) if "page_id" in consulta else 0
            hasta = desde + int(consulta.get("limit", "100"))
            datos = {
                "items": orden[desde:hasta],
                "next_page_id": ids[hasta] if hasta < len(ids) else None,
            }
            cuerpo = json.dumps(datos if respuesta is None else respuesta).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Paginas)
    servidor.daemon_threads = True
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        base = f"http://127.0.0.1:{servidor.server_address[1]}"
        with tui_client.ClienteTui(
            base, "clave-de-la-prueba", timeout_s=PLAZO_HOLGADO_S
        ) as cliente:
            yield cliente, pedidas
    finally:
        servidor.shutdown()
        servidor.server_close()


def _mensaje(numero: int) -> dict[str, Any]:
    return {
        "kind": "MessageEvent",
        "id": f"m{numero}",
        "llm_message": {
            "role": "user",
            "content": [{"type": "text", "text": f"linea {numero}"}],
        },
    }


def test_la_transcripcion_llega_a_lo_mas_nuevo_y_solo_lee_lo_que_falta() -> None:
    eventos = [_mensaje(n) for n in range(250)]
    with _historial_paginado(eventos) as (cliente, pedidas):
        assert cliente.transcripcion("conv-1")[-1]["text"] == "linea 249"
        assert len(pedidas) == 3

        eventos.append(_mensaje(250))
        mensajes = cliente.transcripcion("conv-1")
        assert [m["text"] for m in mensajes] == [f"linea {n}" for n in range(251)]
        assert pedidas[3:] == [
            {"limit": "100", "sort_order": "TIMESTAMP", "page_id": "m249"}
        ]


def test_las_acciones_pendientes_se_buscan_en_todas_las_paginas() -> None:
    eventos = [_mensaje(n) for n in range(250)]
    eventos[5] = {
        "kind": "ActionEvent",
        "id": "vieja",
        "tool_name": "terminal",
        "tool_call_id": "t",
        "action": {
            "command": "ls",
            "reset": False,
            "input": "",
            "timeout": None,
            "kind": "TerminalAction",
        },
    }
    with _historial_paginado(eventos) as (cliente, pedidas):
        [pendiente] = cliente.acciones_pendientes("conv-1")
    assert pendiente.id == "vieja"
    assert pendiente.argumentos == (
        ("command", "ls"),
        ("reset", "false"),
        ("input", ""),
        ("timeout", "null"),
    )
    assert len(pedidas) == 3


@pytest.mark.parametrize(
    "respuesta",
    [
        [],
        {"otra": "cosa"},
        {"items": "x"},
        {"items": [1]},
        {"items": [], "next_page_id": 7},
        # A page that points at itself would be read for ever.
        {"items": [], "next_page_id": "m0"},
        {"items": [{"kind": "ActionEvent", "action": {}}]},
    ],
)
def test_una_pagina_de_eventos_mal_formada_es_un_error(respuesta: Any) -> None:
    with (
        _historial_paginado([_mensaje(0)], respuesta) as (cliente, _pedidas),
        pytest.raises(tui_client.ErrorTui),
    ):
        cliente.acciones_pendientes("conv-1")


@pytest.mark.parametrize(
    ("hasta", "leidas", "paginas"),
    [
        ("", 50, 1),
        ("c10", 50, 1),
        # Beyond the first page: an open one that far back is not a gone one.
        ("c120", 130, 3),
        # Only the whole list says that one does not exist.
        ("borrada", 130, 3),
    ],
)
def test_la_lista_llega_hasta_la_conversacion_abierta(
    hasta: str, leidas: int, paginas: int
) -> None:
    conversaciones = [{"id": f"c{n}"} for n in range(130)]
    with _historial_paginado(conversaciones) as (cliente, pedidas):
        assert cliente.conversaciones(hasta) == conversaciones[:leidas]
        assert len(pedidas) == paginas


@pytest.mark.parametrize(
    "respuesta",
    [
        [],
        {},
        {"items": "x"},
        {"items": [1]},
        {"items": [], "next_page_id": 7},
        # A page that points at itself would be read for ever.
        {"items": [], "next_page_id": "m0"},
    ],
)
def test_una_lista_mal_formada_o_a_medias_es_un_error(respuesta: Any) -> None:
    with (
        _historial_paginado([_mensaje(0)], respuesta) as (cliente, _pedidas),
        pytest.raises(tui_client.ErrorTui),
    ):
        cliente.conversaciones("otra")


@pytest.mark.parametrize("respuesta", [[], {}, {"pendientes": "x"}])
def test_una_bandeja_mal_formada_es_un_error_y_no_una_vacia(respuesta: Any) -> None:
    with (
        _historial_paginado([_mensaje(0)], respuesta) as (cliente, _pedidas),
        pytest.raises(tui_client.ErrorTui),
    ):
        cliente.bandeja()
