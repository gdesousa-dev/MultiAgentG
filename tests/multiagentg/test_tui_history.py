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
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Input, RichLog

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.presentation.tui import TuiApp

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

    def conversaciones(self, limit: int = 50) -> list[dict[str, Any]]:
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
async def _interfaz():
    cliente = ClienteFalso()
    app = TuiApp(cliente, directorio=".")
    try:
        async with app.run_test(size=(200, 40)) as piloto:
            await piloto.pause()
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
            await caso.piloto.pause()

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
            await caso.piloto.pause()

            assert caso.cliente.enviados == [("conv-A", "hola")]
            assert hechos == ["aprobar"]

    asyncio.run(paso())
