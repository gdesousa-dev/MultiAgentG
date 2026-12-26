"""Undo and redo from the terminal interface (spec 017, `mag tui`).

The backend already moves the pointer, the tree and the record together and
answers with `sentido`, `paso`, `resguardo`, `aviso`, `punto` and `limite`
(`historial_agente.Resultado.respuesta`). What is proven here is the
EXPOSURE, and only it:

- in ordinary message mode the exact trimmed `/undo` and `/redo` are history
  commands, and anything else is still a message;
- while the message box is taking an MCP line the MCP branch handles every
  input first: a history command is not intercepted there (that precedence is
  exercised in `test_tui_mcps.py`);
- the recognized command clears the box at once, and with no open
  conversation it only guides: no route, worker, model send or refresh;
- the conversation is captured when the line is submitted, so a later
  selection cannot retarget the operation;
- Textual receives a partial of a coroutine function (never an already
  created coroutine) under the exclusive `enviar` group;
- a validated answer renders only the safe fields and then refreshes; a
  failure leaves the open id and the local history untouched and refreshes
  nothing.

What is fake here: `ClienteTui` (a subclass with every route answered and the
history recorded) and the refresh boundary when a test asserts the call. The
app is the real one, run headless through textual's Pilot.
"""

import asyncio
import functools
import inspect
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from operator import itemgetter
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Input, OptionList, RichLog

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.presentation.tui import TuiApp
from tests.multiagentg.espera_tui import hasta, quieto, sin_temporizador
from tests.multiagentg.plazos import RETENCION_S

#: What the route answers for a successful undo, with the fields the screen
#: may render and extra ones it never may.
_RESPUESTA_OK: dict[str, Any] = {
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


class ClienteFalso(tui_client.ClienteTui):
    """The client of the app, with every route answered and the history recorded.

    No socket is opened: the subclass keeps the constructor's identity (a
    loopback base and one token) and answers every method the app calls. What
    the app asked of the history and of the model is kept, so a test asserts
    the DOOR that was used and not only what ended up on screen.
    """

    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:9", "t" * 32)
        self.historial: list[tuple[str, str]] = []
        self.enviados: list[tuple[str, str]] = []
        self.lecturas = 0
        self.respuesta: dict[str, Any] = dict(_RESPUESTA_OK)
        self.error: tui_client.ErrorTui | None = None
        self.conversaciones_fijas: list[dict[str, Any]] = []

    def deshacer(self, conversacion: str) -> dict[str, Any]:
        self.historial.append(("deshacer", conversacion))
        if self.error is not None:
            raise self.error
        return self.respuesta

    def rehacer(self, conversacion: str) -> dict[str, Any]:
        self.historial.append(("rehacer", conversacion))
        if self.error is not None:
            raise self.error
        return self.respuesta

    def enviar(self, conversacion: str, texto: str) -> None:
        self.enviados.append((conversacion, texto))

    def informacion(self) -> dict[str, Any]:
        self.lecturas += 1
        return {"version": "0.0.0-prueba"}

    def conversaciones(self, hasta: str = "", limit: int = 50) -> list[dict[str, Any]]:
        self.lecturas += 1
        return list(self.conversaciones_fijas)

    def sesion_viva(self) -> dict[str, Any]:
        self.lecturas += 1
        return {}

    def transcripcion(self, conversacion: str) -> list[dict[str, str]]:
        self.lecturas += 1
        return []

    def conversacion(self, conversacion: str) -> dict[str, Any]:
        self.lecturas += 1
        return {}

    def acciones_pendientes(
        self, conversacion: str
    ) -> tuple[tui_client.AccionPendiente, ...]:
        self.lecturas += 1
        return (tui_client.AccionPendiente("a1", "terminal", ()),)

    def bandeja(self) -> list[dict[str, Any]]:
        self.lecturas += 1
        return []

    def servidores_mcp(self) -> list[dict[str, Any]]:
        self.lecturas += 1
        return []


class _Caso:
    """The app, headless, with its fake client and what it has painted."""

    def __init__(self, app: TuiApp, piloto: Any, cliente: ClienteFalso) -> None:
        self.app = app
        self.piloto = piloto
        self.cliente = cliente

    def lineas(self) -> list[str]:
        """The transcript, one entry per rendered line."""
        return [
            "".join(segmento.text for segmento in tira)
            for tira in self.app.query_one("#transcripcion", RichLog).lines
        ]

    def texto(self) -> str:
        return "\n".join(self.lineas())

    def texto_plano(self) -> str:
        """The transcript with its line wrapping undone, for a field assertion."""
        return " ".join(self.texto().split())

    def entrada(self) -> Input:
        return self.app.query_one("#entrada", Input)


@asynccontextmanager
async def _interfaz(size: tuple[int, int] = (200, 40)):
    cliente = ClienteFalso()
    app = TuiApp(cliente, directorio=".")
    try:
        with sin_temporizador():
            async with app.run_test(size=size) as piloto:
                # The paint of the mount is over before the test sets anything.
                await quieto(app, piloto)
                yield _Caso(app, piloto, cliente)
    finally:
        cliente.close()


@pytest.fixture(autouse=True)
def _estado_propio(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "estado"))


def _evento(entrada: Any, valor: str) -> Any:
    """The Input.Submitted the handler reads: its value and the widget it clears."""
    return SimpleNamespace(value=valor, input=entrada)


def _capturar_trabajos(
    app: TuiApp, monkeypatch: pytest.MonkeyPatch
) -> list[dict[str, Any]]:
    trabajos: list[dict[str, Any]] = []

    def capturar(trabajo: Any, **opciones: Any) -> None:
        trabajos.append({"trabajo": trabajo, **opciones})

    monkeypatch.setattr(app, "run_worker", capturar)
    return trabajos


def _de_historial(trabajos: list[dict[str, Any]]) -> dict[str, Any]:
    [enviar] = [trabajo for trabajo in trabajos if trabajo.get("name") == "enviar"]
    return enviar


# --- The command, recognized before the model -----------------------------------


@pytest.mark.parametrize(
    ("linea", "sentido"), [("/undo", "deshacer"), ("  /redo  ", "rehacer")]
)
def test_el_comando_exacto_se_limpia_y_lanza_un_parcial_diferido(
    linea: str, sentido: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            entrada = caso.entrada()
            entrada.value = linea
            trabajos = _capturar_trabajos(caso.app, monkeypatch)

            caso.app.on_input_submitted(_evento(entrada, linea))

            # Cleared immediately, before any work exists.
            assert entrada.value == ""
            enviar = _de_historial(trabajos)
            assert enviar["exclusive"] is True
            trabajo = enviar["trabajo"]
            assert isinstance(trabajo, functools.partial)
            # A coroutine FUNCTION handed to Textual, never an already created
            # coroutine: an orphaned one is a warning and a lost operation.
            assert not inspect.iscoroutine(trabajo)
            assert inspect.iscoroutinefunction(trabajo.func)
            assert trabajo.args == (sentido, "conv-A")
            # Deferred: nothing was called yet.
            assert caso.cliente.historial == []

    asyncio.run(paso())


def test_la_conversacion_se_captura_al_enviar_no_al_ejecutar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            entrada = caso.entrada()
            trabajos = _capturar_trabajos(caso.app, monkeypatch)
            caso.app.on_input_submitted(_evento(entrada, "/undo"))
            trabajo = _de_historial(trabajos)["trabajo"]

            # A later selection change, after the line was submitted.
            caso.app.abierta = "conv-B"
            refrescos: list[str] = []

            async def refrescar() -> None:
                refrescos.append("refresco")

            monkeypatch.setattr(caso.app, "_refrescar", refrescar)
            await trabajo()

            # The operation kept the submission-time conversation, and the
            # history never retargeted (nor reassigned) what is open now.
            assert caso.cliente.historial == [("deshacer", "conv-A")]
            assert caso.app.abierta == "conv-B"
            assert refrescos == ["refresco"]

    asyncio.run(paso())


@pytest.mark.parametrize(
    "linea", ["/undo ya", "/undo!", "/UNDO", "/redo algo", "hola", "/deshacer"]
)
def test_lo_que_no_es_el_comando_exacto_sigue_siendo_un_mensaje(
    linea: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            entrada = caso.entrada()
            trabajos = _capturar_trabajos(caso.app, monkeypatch)

            caso.app.on_input_submitted(_evento(entrada, linea))

            enviar = _de_historial(trabajos)
            trabajo = enviar["trabajo"]
            assert isinstance(trabajo, functools.partial)
            assert trabajo.func.__name__ == "_enviar"
            assert trabajo.args == (linea.strip(),)
            assert caso.cliente.historial == []

    asyncio.run(paso())


@pytest.mark.parametrize("linea", ["", "   "])
def test_la_entrada_vacia_no_hace_nada(
    linea: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            entrada = caso.entrada()
            trabajos = _capturar_trabajos(caso.app, monkeypatch)

            caso.app.on_input_submitted(_evento(entrada, linea))

            assert trabajos == []
            assert caso.cliente.historial == []
            assert caso.cliente.enviados == []

    asyncio.run(paso())


def test_sin_conversacion_abierta_el_comando_solo_guia(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = ""
            entrada = caso.entrada()
            entrada.value = "/undo"
            trabajos = _capturar_trabajos(caso.app, monkeypatch)
            lecturas = caso.cliente.lecturas

            caso.app.on_input_submitted(_evento(entrada, "/undo"))

            # The composer is already cleared, and the guidance is the exact
            # one of the product, as its single rendered line: no route,
            # worker, model send or refresh.
            assert entrada.value == ""
            assert caso.lineas() == ["(sin conversación abierta: ctrl+n crea una)"]
            assert trabajos == []
            assert caso.cliente.historial == []
            assert caso.cliente.enviados == []
            assert caso.cliente.lecturas == lecturas

    asyncio.run(paso())


# --- The outcome: safe fields, then the existing refresh ---------------------------


def test_el_exito_pinta_solo_los_campos_seguros_y_refresca(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            caso.cliente.respuesta = {
                **_RESPUESTA_OK,
                "campo-extra": "campo-extra-secreto",
                "paso": {
                    **_RESPUESTA_OK["paso"],
                    "pre": "guardado-antes-secreto",
                    "rutas": ["ruta-secreta.txt"],
                },
            }
            refrescos: list[str] = []

            async def refrescar() -> None:
                refrescos.append("refresco")

            monkeypatch.setattr(caso.app, "_refrescar", refrescar)

            await caso.app._historial("deshacer", "conv-A")

            texto = caso.texto_plano()
            assert "deshacer" in texto
            assert "paso-1" in texto
            assert "punto 2" in texto
            assert "stash@{0}" in texto
            assert _RESPUESTA_OK["aviso"] in texto
            # What was not part of the safe fields is never painted.
            assert "campo-extra-secreto" not in texto
            assert "guardado-antes-secreto" not in texto
            assert "ruta-secreta.txt" not in texto
            assert refrescos == ["refresco"]
            assert caso.app.abierta == "conv-A"

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("sentido", "metodo"), [("deshacer", "deshacer"), ("rehacer", "rehacer")]
)
def test_cada_sentido_llama_su_metodo(
    sentido: str, metodo: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            caso.cliente.respuesta = {**_RESPUESTA_OK, "sentido": sentido}
            refrescos: list[str] = []

            async def refrescar() -> None:
                refrescos.append("refresco")

            monkeypatch.setattr(caso.app, "_refrescar", refrescar)

            await caso.app._historial(sentido, "conv-A")

            assert caso.cliente.historial == [(metodo, "conv-A")]
            assert f"historial: {sentido}" in caso.texto_plano()
            assert refrescos == ["refresco"]

    asyncio.run(paso())


def test_un_resguardo_vacio_no_se_pinta(monkeypatch: pytest.MonkeyPatch) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            caso.cliente.respuesta = {
                **_RESPUESTA_OK,
                "resguardo": "",
                "aviso": "the tree was clean: there was nothing to set aside",
            }
            refrescos: list[str] = []

            async def refrescar() -> None:
                refrescos.append("refresco")

            monkeypatch.setattr(caso.app, "_refrescar", refrescar)

            await caso.app._historial("deshacer", "conv-A")

            # The empty field is omitted, never left as a label with nothing
            # after it: the message already says the tree was clean.
            assert caso.texto_plano() == (
                "(historial: deshacer · paso paso-1 · punto 2 · "
                "the tree was clean: there was nothing to set aside)"
            )
            assert refrescos == ["refresco"]

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("codigo", "detalle"),
    [
        (409, "there is nothing to undo"),
        (0, "invalid history response"),
    ],
)
def test_un_error_no_refresca_ni_cambia_la_conversacion(
    codigo: int, detalle: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            caso.cliente.error = tui_client.ErrorTui(codigo, detalle)
            refrescos: list[str] = []

            async def refrescar() -> None:
                refrescos.append("refresco")

            monkeypatch.setattr(caso.app, "_refrescar", refrescar)

            await caso.app._historial("deshacer", "conv-A")
            # A refresh asked for as a worker has had its turn too.
            await _quieto(caso)

            texto = caso.texto()
            assert detalle in texto
            # No fabricated success, no refresh and the open id untouched.
            assert "paso-1" not in texto
            assert refrescos == []
            assert caso.app.abierta == "conv-A"
            assert caso.cliente.historial == [("deshacer", "conv-A")]

    asyncio.run(paso())


# --- The worker groups ------------------------------------------------------------


def test_el_grupo_enviar_coordina_solo_enviar_e_historial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`enviar` is the group of the message and the history, and of nothing else."""
    cliente = ClienteFalso()
    app = TuiApp(cliente, directorio=".")
    nombres: list[str] = []

    def capturar(trabajo: Any, **opciones: Any) -> None:
        nombres.append(str(opciones.get("name")))

    try:
        monkeypatch.setattr(app, "run_worker", capturar)
        app.action_nueva()
        app.action_aprobar()
        app.action_probar_mcp()
        app.action_refrescar()
        app.abierta = "conv-A"
        entrada = SimpleNamespace(value="")
        app.on_input_submitted(_evento(entrada, "hola"))
        app.on_input_submitted(_evento(entrada, "/undo"))
    finally:
        cliente.close()

    assert nombres == ["crear", "resolver", "mcp", "refresco", "enviar", "enviar"]


@pytest.mark.parametrize(
    ("trabajo", "pedir"),
    [
        ("_crear", lambda app: app.action_nueva()),
        ("_resolver", lambda app: app.action_aprobar()),
        ("_responder_opcion", lambda app: app.action_opcion("1")),
        ("_probar_mcp", lambda app: app.action_probar_mcp()),
        (
            "_enviar",
            lambda app: app.on_input_submitted(
                _evento(SimpleNamespace(value=""), "hola")
            ),
        ),
    ],
)
def test_el_refresco_no_cancela_lo_que_la_persona_pidio(
    trabajo: str, pedir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refresh of the timer can be due before the worker had its first turn.

    On a loaded machine the screen's one-second refresh is always due, and an
    exclusive worker cancels every other of its group: the key the person
    pressed did nothing at all.
    """

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            hechos: list[str] = []

            async def hacer(*_argumentos: Any) -> None:
                hechos.append(trabajo)

            monkeypatch.setattr(caso.app, trabajo, hacer)

            pedir(caso.app)
            caso.app.action_refrescar()
            await _quieto(caso)

            assert hechos == [trabajo]

    asyncio.run(paso())


def test_aprobar_no_cancela_el_mensaje_que_aun_no_salio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            hechos: list[str] = []

            async def aprobar(*_argumentos: Any) -> None:
                hechos.append("aprobar")

            monkeypatch.setattr(caso.app, "_resolver", aprobar)

            caso.app.on_input_submitted(_evento(caso.entrada(), "hola"))
            caso.app.action_aprobar()
            await _quieto(caso)

            assert caso.cliente.enviados == [("conv-A", "hola")]
            assert hechos == ["aprobar"]

    asyncio.run(paso())


# --- The requests that take long: off the screen's loop ---------------------------


class _Retenida:
    """A route of the server that answers when the test lets it go."""

    def __init__(self, respuesta: Any = None, fallo: str = "") -> None:
        self.respuesta = respuesta
        self.fallo = fallo
        self.llamadas: list[tuple[Any, ...]] = []
        self.soltar = threading.Event()
        #: Whether each call was let go by the test and not by the retention: a
        #: call held on the screen's loop keeps the test from ever letting go.
        self.sueltas: list[bool] = []

    def __call__(self, *argumentos: Any) -> Any:
        self.llamadas.append(argumentos)
        self.sueltas.append(self.soltar.wait(RETENCION_S))
        if self.fallo:
            raise tui_client.ErrorTui(0, self.fallo)
        return self.respuesta


async def _hasta(caso: _Caso, condicion: Callable[[], object]) -> None:
    await hasta(caso.piloto, condicion)


async def _quieto(caso: _Caso) -> None:
    await quieto(caso.app, caso.piloto)


async def _atendida(caso: _Caso, pedir: Callable[[TuiApp], None]) -> None:
    """Press a key and wait for the outcome of the work it started, and only of
    that: another one may be held back by the test."""
    antes = set(caso.app.workers)
    pedir(caso.app)
    nuevos = set(caso.app.workers) - antes
    assert nuevos
    await _hasta(caso, lambda: all(trabajo.is_finished for trabajo in nuevos))


async def _recogidas(caso: _Caso, cuantas: int) -> None:
    """`cuantas` written lines have been taken up and wait for their turn."""
    await _hasta(caso, lambda: len(caso.app._pedidos) == cuantas)
    await caso.piloto.pause()


def _escribir(caso: _Caso, linea: str) -> None:
    caso.app.on_input_submitted(_evento(caso.entrada(), linea))


@pytest.mark.parametrize(
    ("ruta", "pedir"),
    [
        ("crear", lambda caso: caso.app.action_nueva()),
        ("enviar", lambda caso: _escribir(caso, "hola")),
    ],
)
def test_la_pantalla_contesta_mientras_el_servidor_monta_el_agente(
    ruta: str,
    pedir: Callable[[_Caso], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida("conv-nueva")
            monkeypatch.setattr(caso.cliente, ruta, retenida)

            pedir(caso)
            await _hasta(caso, lambda: bool(retenida.llamadas))
            await caso.piloto.press("o", "k")

            assert caso.entrada().value == "ok"
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(retenida.sueltas))
            assert retenida.sueltas == [True]

    asyncio.run(paso())


def test_los_mensajes_salen_de_uno_en_uno_y_en_orden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida()
            monkeypatch.setattr(caso.cliente, "enviar", retenida)

            for linea in ("uno", "dos", "tres"):
                _escribir(caso, linea)
                await caso.piloto.pause()
            _escribir(caso, "/undo")
            await caso.piloto.pause()

            # One on its way; the rest, the history included, wait their turn.
            await _hasta(caso, lambda: bool(retenida.llamadas))
            assert retenida.llamadas == [("conv-A", "uno")]
            assert caso.cliente.historial == []
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(caso.cliente.historial))
            assert retenida.llamadas == [
                ("conv-A", "uno"),
                ("conv-A", "dos"),
                ("conv-A", "tres"),
            ]

    asyncio.run(paso())


def test_el_fallo_de_un_envio_que_otro_adelanto_se_dice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida(fallo="el servidor se fue")
            monkeypatch.setattr(caso.cliente, "enviar", retenida)

            _escribir(caso, "uno")
            await _hasta(caso, lambda: bool(retenida.llamadas))
            _escribir(caso, "dos")
            await _recogidas(caso, 2)
            retenida.soltar.set()

            await _hasta(
                caso,
                lambda: caso.texto_plano().count("el servidor se fue") == 2,
            )

    asyncio.run(paso())


def test_lo_escrito_mientras_se_crea_va_a_la_conversacion_nueva(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida("conv-nueva")
            monkeypatch.setattr(caso.cliente, "crear", retenida)

            caso.app.action_nueva()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            assert retenida.sueltas == []  # still on its way
            _escribir(caso, "hola")
            await _recogidas(caso, 1)
            assert caso.cliente.enviados == []
            retenida.soltar.set()

            await _hasta(caso, lambda: bool(caso.cliente.enviados))
            assert caso.cliente.enviados == [("conv-nueva", "hola")]

    asyncio.run(paso())


def test_elegir_otra_mientras_se_crea_manda_sobre_la_nueva(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}, {"id": "conv-B"}]
            caso.app.action_refrescar()
            await _hasta(caso, lambda: caso.app.abierta == "conv-A")
            retenida = _Retenida("conv-nueva")
            monkeypatch.setattr(caso.cliente, "crear", retenida)

            caso.app.action_nueva()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            assert retenida.sueltas == []  # still on its way
            lista = caso.app.query_one("#conversaciones", OptionList)
            lista.highlighted = 1
            lista.action_select()
            await _hasta(caso, lambda: caso.app.abierta == "conv-B")
            _escribir(caso, "hola")
            await _hasta(caso, lambda: bool(caso.cliente.enviados))
            assert caso.cliente.enviados == [("conv-B", "hola")]
            retenida.soltar.set()

            await _hasta(caso, lambda: "conversación nueva" in caso.texto_plano())
            assert caso.app.abierta == "conv-B"

    asyncio.run(paso())


def test_lo_escrito_a_una_conversacion_que_no_se_creo_no_va_a_otra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida(fallo="sin cerebro")
            monkeypatch.setattr(caso.cliente, "crear", retenida)

            caso.app.action_nueva()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            _escribir(caso, "borra los temporales")
            await _recogidas(caso, 1)
            retenida.soltar.set()

            # Said, with the text, so that it can be written again.
            await _hasta(caso, lambda: "borra los temporales" in caso.texto_plano())
            assert caso.cliente.enviados == []

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("teclas", "enviados", "historial"),
    [
        (("uno", "dos"), [("conv-A", "uno"), ("conv-A", "dos")], []),
        (("/undo", "uno"), [("conv-A", "uno")], [("deshacer", "conv-A")]),
        (("ctrl+n", "uno"), [("conv-nueva", "uno")], []),
        (
            ("uno", "ctrl+n", "dos"),
            [("conv-A", "uno"), ("conv-nueva", "dos")],
            [],
        ),
    ],
)
def test_nada_de_lo_pedido_antes_del_primer_turno_se_pierde(
    teclas: tuple[str, ...],
    enviados: list[tuple[str, str]],
    historial: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keys that pile up are handled one after another, before any worker of
    theirs has had a turn: a newer line cancels the worker of the one before."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            monkeypatch.setattr(caso.cliente, "crear", lambda _d: "conv-nueva")

            for tecla in teclas:
                if tecla == "ctrl+n":
                    caso.app.action_nueva()
                else:
                    _escribir(caso, tecla)

            await _hasta(
                caso,
                lambda: (
                    len(caso.cliente.enviados) == len(enviados)
                    and len(caso.cliente.historial) == len(historial)
                ),
            )
            # Order is promised within a conversation only: each one sends on
            # its own turn, so two of them may arrive either way.
            destino = itemgetter(0)
            assert sorted(caso.cliente.enviados, key=destino) == sorted(
                enviados, key=destino
            )
            assert caso.cliente.historial == historial

    asyncio.run(paso())


# --- What a pending creation may and may not hold up -------------------------------


@pytest.mark.parametrize(
    ("orden", "ruta"), [("/undo", "deshacer"), ("/redo", "rehacer")]
)
def test_el_historial_pedido_mientras_se_crea_va_a_la_nueva(
    orden: str, ruta: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is written then is for the conversation on its way: the one still on
    screen is not rolled back in its place."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida("conv-nueva")
            monkeypatch.setattr(caso.cliente, "crear", retenida)

            caso.app.action_nueva()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            _escribir(caso, orden)
            await _recogidas(caso, 1)

            assert caso.cliente.historial == []
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(caso.cliente.historial))
            assert caso.cliente.historial == [(ruta, "conv-nueva")]

    asyncio.run(paso())


def test_con_nada_abierto_lo_escrito_tras_ctrl_n_va_a_la_nueva(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            retenida = _Retenida("conv-nueva")
            monkeypatch.setattr(caso.cliente, "crear", retenida)

            caso.app.action_nueva()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            _escribir(caso, "hola")
            await _recogidas(caso, 1)

            # A second ctrl+n would create a second conversation.
            assert "ctrl+n crea una" not in caso.texto_plano()
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(caso.cliente.enviados))
            assert caso.cliente.enviados == [("conv-nueva", "hola")]

    asyncio.run(paso())


@pytest.mark.parametrize("retenido", ["crear", "enviar"])
def test_lo_que_espera_una_conversacion_no_detiene_a_las_demas(
    retenido: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}, {"id": "conv-B"}]
            caso.app.action_refrescar()
            await _hasta(caso, lambda: caso.app.abierta == "conv-A")
            retenida = _Retenida("conv-nueva")
            if retenido == "crear":
                monkeypatch.setattr(caso.cliente, "crear", retenida)
                caso.app.action_nueva()
                _escribir(caso, "para la nueva")
            else:
                enviar = caso.cliente.enviar

                def enviar_a(conversacion: str, texto: str) -> None:
                    if conversacion == "conv-A":
                        retenida(conversacion, texto)
                    enviar(conversacion, texto)

                monkeypatch.setattr(caso.cliente, "enviar", enviar_a)
                _escribir(caso, "para la primera")
            await _hasta(caso, lambda: bool(retenida.llamadas))

            lista = caso.app.query_one("#conversaciones", OptionList)
            lista.highlighted = 1
            lista.action_select()
            await _hasta(caso, lambda: caso.app.abierta == "conv-B")
            _escribir(caso, "para B")
            await _hasta(caso, lambda: ("conv-B", "para B") in caso.cliente.enviados)
            _escribir(caso, "/undo")
            await _hasta(caso, lambda: bool(caso.cliente.historial))

            assert caso.cliente.historial == [("deshacer", "conv-B")]
            assert retenida.sueltas == []  # the other one is still waiting
            retenida.soltar.set()
            await _hasta(caso, lambda: len(caso.cliente.enviados) == 2)

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("orden", "ruta"), [("/undo", "deshacer"), ("/redo", "rehacer")]
)
def test_una_orden_de_historial_sin_contestar_queda_sin_confirmar(
    orden: str, ruta: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`run` says what is left unconfirmed when the terminal is closed."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "conv-A"
            retenida = _Retenida(dict(_RESPUESTA_OK, sentido=ruta))
            monkeypatch.setattr(caso.cliente, ruta, retenida)

            _escribir(caso, orden)
            await _hasta(caso, lambda: bool(retenida.llamadas))

            assert caso.app.sin_confirmar == [orden]
            retenida.soltar.set()
            await _hasta(caso, lambda: caso.app.sin_confirmar == [])

    asyncio.run(paso())


# --- Reading and answering, off the screen's loop ----------------------------------

_PREGUNTA = {"id": "p1", "operacion": "¿A o B?", "opciones": ["A", "B"]}


@pytest.mark.parametrize(
    "ruta",
    [
        "informacion",
        "conversaciones",
        "sesion_viva",
        "transcripcion",
        "conversacion",
        "bandeja",
        "servidores_mcp",
    ],
)
def test_la_pantalla_contesta_mientras_se_lee_el_servidor(
    ruta: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.app.abierta = "" if ruta == "sesion_viva" else "conv-A"
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}]
            vacio: Any = {} if ruta in ("informacion", "sesion_viva") else []
            retenida = _Retenida({} if ruta == "conversacion" else vacio)
            monkeypatch.setattr(caso.cliente, ruta, retenida)

            caso.app.action_refrescar()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            await caso.piloto.press("o", "k")

            assert caso.entrada().value == "ok"
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(retenida.sueltas))
            assert retenida.sueltas[0] is True

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("ruta", "pendientes", "pedir"),
    [
        ("aprobar", [{"id": "p1"}], lambda app: app.action_aprobar()),
        ("denegar", [{"id": "p1"}], lambda app: app.action_denegar()),
        ("responder_pregunta", [_PREGUNTA], lambda app: app.action_opcion("1")),
        ("responder", [], lambda app: app.action_aprobar()),
    ],
)
def test_la_pantalla_contesta_mientras_se_resuelve_una_confirmacion(
    ruta: str,
    pendientes: list[dict[str, Any]],
    pedir: Callable[[TuiApp], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}]
            monkeypatch.setattr(caso.cliente, "bandeja", lambda: pendientes)
            monkeypatch.setattr(
                caso.cliente,
                "conversacion",
                lambda _c: {"execution_status": "waiting_for_confirmation"},
            )
            retenida = _Retenida()
            monkeypatch.setattr(caso.cliente, ruta, retenida)
            caso.app.action_refrescar()
            await _hasta(
                caso,
                lambda: (
                    len(caso.app.pendientes) == len(pendientes)
                    and caso.app._estado_de_abierta == "waiting_for_confirmation"
                ),
            )

            pedir(caso.app)
            await _hasta(caso, lambda: bool(retenida.llamadas))
            await caso.piloto.press("o", "k")

            assert caso.entrada().value == "ok"
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(retenida.sueltas))
            assert retenida.sueltas == [True]

    asyncio.run(paso())


_DE_B = {"role": "user", "text": "de B"}


def test_lo_leido_de_una_conversacion_no_se_pinta_en_la_que_se_eligio_despues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}, {"id": "conv-B"}]
            caso.app.action_refrescar()
            await _hasta(caso, lambda: caso.app.abierta == "conv-A")
            retenida = _Retenida([{"role": "user", "text": "solo de A"}])
            monkeypatch.setattr(
                caso.cliente,
                "transcripcion",
                lambda c: retenida(c) if c == "conv-A" else [_DE_B],
            )
            monkeypatch.setattr(
                caso.cliente,
                "conversacion",
                lambda c: (
                    {"execution_status": "waiting_for_confirmation"}
                    if c == "conv-A"
                    else {}
                ),
            )
            caso.app.action_refrescar()
            await _hasta(caso, lambda: bool(retenida.llamadas))

            lista = caso.app.query_one("#conversaciones", OptionList)
            lista.highlighted = 1
            lista.action_select()
            await _hasta(caso, lambda: caso.app.abierta == "conv-B")
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(retenida.sueltas))
            await _quieto(caso)

            assert "de B" in caso.texto_plano()
            assert "solo de A" not in caso.texto_plano()
            assert caso.app._estado_de_abierta != "waiting_for_confirmation"

    asyncio.run(paso())


def test_lo_que_esperaba_en_una_conversacion_no_se_aprueba_en_otra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The status on screen is of the one before until the next read: ctrl+a
    pressed in between must not approve what the person has not seen."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}, {"id": "conv-B"}]
            monkeypatch.setattr(
                caso.cliente,
                "conversacion",
                lambda _c: {"execution_status": "waiting_for_confirmation"},
            )
            respuestas: list[str] = []
            monkeypatch.setattr(
                caso.cliente,
                "responder",
                lambda c, _aceptar: respuestas.append(c),
            )
            caso.app.action_refrescar()
            await _hasta(
                caso,
                lambda: caso.app._estado_de_abierta == "waiting_for_confirmation",
            )
            retenida = _Retenida({})
            monkeypatch.setattr(caso.cliente, "informacion", retenida)

            lista = caso.app.query_one("#conversaciones", OptionList)
            lista.highlighted = 1
            lista.action_select()
            await _hasta(caso, lambda: caso.app.abierta == "conv-B")
            await _atendida(caso, lambda app: app.action_aprobar())
            retenida.soltar.set()

            assert respuestas == []

    asyncio.run(paso())


def test_una_lista_leida_antes_de_crear_no_quita_la_conversacion_nueva(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}]
            caso.app.abierta = ""
            anterior = _Retenida([{"id": "conv-A"}])
            completa = [{"id": "conv-A"}, {"id": "conv-nueva"}]
            monkeypatch.setattr(
                caso.cliente,
                "conversaciones",
                lambda _hasta: anterior() if not anterior.llamadas else completa,
            )
            monkeypatch.setattr(caso.cliente, "crear", lambda _d: "conv-nueva")

            caso.app.action_refrescar()
            await _hasta(caso, lambda: bool(anterior.llamadas))
            caso.app.action_nueva()
            await _hasta(caso, lambda: caso.app.abierta == "conv-nueva")
            anterior.soltar.set()
            await _hasta(caso, lambda: len(caso.app.conversaciones) == 2)

            assert caso.app.abierta == "conv-nueva"

    asyncio.run(paso())


def test_una_confirmacion_no_se_contesta_dos_veces_mientras_sale_la_primera(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the screen answering, a second ctrl+a arrives while the first answer
    is out: it could reach what the agent asks next, which nobody has seen."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-A"}]
            monkeypatch.setattr(
                caso.cliente,
                "conversacion",
                lambda _c: {"execution_status": "waiting_for_confirmation"},
            )
            retenida = _Retenida()
            monkeypatch.setattr(caso.cliente, "responder", retenida)
            caso.app.action_refrescar()
            await _hasta(
                caso,
                lambda: caso.app._estado_de_abierta == "waiting_for_confirmation",
            )

            caso.app.action_aprobar()
            await _hasta(caso, lambda: bool(retenida.llamadas))
            await _atendida(caso, lambda app: app.action_aprobar())

            assert retenida.llamadas == [("conv-A", True)]
            assert "aún no ha llegado" in caso.texto_plano()
            retenida.soltar.set()
            await _hasta(caso, lambda: bool(retenida.sueltas))

    asyncio.run(paso())


def test_una_lectura_en_curso_no_se_cancela_ni_se_duplica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A server slower than the timer must still get the screen painted: what
    is asked meanwhile is one more paint, after the one under way."""

    async def paso() -> None:
        async with _interfaz() as caso:
            retenida = _Retenida([{"id": "conv-A"}])
            monkeypatch.setattr(caso.cliente, "conversaciones", retenida)
            caso.app.action_refrescar()
            await _hasta(caso, lambda: bool(retenida.llamadas))

            await _atendida(caso, lambda app: app.action_refrescar())
            await _atendida(caso, lambda app: app.action_refrescar())

            assert len(retenida.llamadas) == 1
            retenida.soltar.set()
            # The one under way paints, and then one more reads again.
            await _hasta(caso, lambda: len(retenida.llamadas) == 2)
            await _quieto(caso)
            assert caso.app.abierta == "conv-A"
            assert len(retenida.llamadas) == 2

    asyncio.run(paso())


def test_una_lista_que_no_se_pudo_leer_no_cierra_ni_cambia_la_conversacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What was not read says nothing: the person stays where they were, and
    what they type goes there."""

    async def paso() -> None:
        async with _interfaz() as caso:
            caso.cliente.conversaciones_fijas = [{"id": "conv-B"}, {"id": "conv-A"}]
            caso.app.action_refrescar()
            await _quieto(caso)
            lista = caso.app.query_one("#conversaciones", OptionList)
            lista.highlighted = 1
            lista.action_select()
            await _quieto(caso)
            assert caso.app.abierta == "conv-A"

            def rota(*_argumentos: Any) -> list[dict[str, Any]]:
                raise tui_client.ErrorTui(503, "la lista no contesta")

            monkeypatch.setattr(caso.cliente, "conversaciones", rota)
            caso.app.action_refrescar()
            await _quieto(caso)

            assert "no se pudo leer la lista: la lista no contesta" in (
                caso.texto_plano()
            )
            assert caso.app.abierta == "conv-A"
            assert lista.option_count == 2
            _escribir(caso, "hola")
            await _quieto(caso)
            assert caso.cliente.enviados == [("conv-A", "hola")]

    asyncio.run(paso())


def test_la_lista_se_pide_hasta_la_conversacion_abierta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The client reads as far back as the open one, so it has to be told."""

    async def paso() -> None:
        async with _interfaz() as caso:
            pedidas: list[tuple[Any, ...]] = []

            def listar(*argumentos: Any) -> list[dict[str, Any]]:
                pedidas.append(argumentos)
                return [{"id": "conv-A"}]

            monkeypatch.setattr(caso.cliente, "conversaciones", listar)
            caso.app.abierta = "conv-A"
            caso.app.action_refrescar()
            await _quieto(caso)

            assert pedidas == [("conv-A",)]

    asyncio.run(paso())
