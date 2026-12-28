"""The terminal interface paints the terminal plugins (B-33).

The list of terminal plugins is the terminal's own configuration: declared in
`plugins_terminal.toml` of the state directory and read from here, never from
the server. That is what is proven, and it is proven in the form that matters:
with a server that does not answer at all —the client refuses every call— the
list is still painted, with the order, the state and the options the manifest
declares.

Everything false in this file is marked as false: the plugin folders are
`falso-de-b33` and `equipo.aviso` and carry a file that says so. What is NOT
proven is a human looking at a real terminal: the app is driven headless with
textual's Pilot, which presses real events on the real widgets.
"""

import asyncio
from pathlib import Path

import pytest
from textual.visual import visualize
from textual.widgets import OptionList

from multiagentg.infrastructure.agent_server.tui_client import ClienteTui, ErrorTui
from multiagentg.infrastructure.plugins.terminal import PluginTerminal
from multiagentg.presentation.tui import TuiApp, _linea_de_terminal

MARCA = "plugin falso de la prueba B-33: no es un plugin real"


class ClienteMudo(ClienteTui):
    """A client that refuses every call: a server that does not answer.

    It is the real client over an address that answers nothing —127.0.0.1:9,
    the discard port—, with the routes the interface asks on mount overridden
    to say that the server does not answer. No socket is opened: the
    interface's own routes are the ones that would open one, and none of them
    survives this client.
    """

    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:9", "clave-falsa-de-la-prueba-b33")

    def informacion(self) -> dict:
        raise ErrorTui(503, "el servidor no contesta")

    def conversaciones(self, hasta: str = "", limit: int = 50) -> list:
        raise ErrorTui(503, "el servidor no contesta")

    def sesion_viva(self) -> dict:
        raise ErrorTui(503, "el servidor no contesta")

    def bandeja(self) -> list:
        raise ErrorTui(503, "el servidor no contesta")


def _plugin(ruta: Path) -> None:
    ruta.mkdir(parents=True, exist_ok=True)
    (ruta / "LEEME.md").write_text(MARCA + "\n", encoding="utf-8")


@pytest.fixture
def estado(tmp_path: Path, monkeypatch) -> Path:
    """A state directory with two fake plugins and the manifest that decides them."""
    carpeta = tmp_path / "estado"
    _plugin(carpeta / "plugins" / "falso-de-b33")
    _plugin(carpeta / "plugins" / "equipo.aviso")
    (carpeta / "plugins_terminal.toml").write_text(
        'plugins = ["*", "-equipo.aviso",'
        ' { name = "falso-de-b33", options = { compacto = true } }]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("MULTIAGENTG_HOME", str(carpeta))
    return carpeta


def _lineas_de(app: TuiApp) -> list[str]:
    """The lines as the list renders them: markup would eat what is in brackets."""
    lista = app.query_one("#plugins", OptionList)
    return [visualize(lista, opcion.prompt).plain for opcion in lista.options]


def test_the_list_is_painted_even_when_the_server_does_not_answer(estado):
    """The terminal's own list does not wait for the server to answer.

    The panel is painted before the server is asked at all, so a remote
    server that is unreachable leaves the declared order, the declared state
    and the declared options exactly where they were.
    """

    async def caso() -> list[str]:
        app = TuiApp(ClienteMudo(), directorio=".")
        async with app.run_test(size=(120, 40)) as pilot:
            for _ in range(60):
                await pilot.pause(0.05)
                if len(app.query_one("#plugins", OptionList).options) == 2:
                    break
            return _lineas_de(app)

    assert [linea.split(" (")[0] for linea in asyncio.run(caso())] == [
        "equipo.aviso [apagado]",
        "falso-de-b33 [activo] compacto=True",
    ]


def test_one_line_carries_the_state_and_the_options():
    """The line of a plugin says its state and its options, in that order."""
    assert (
        _linea_de_terminal(PluginTerminal(nombre="x", activo=True, motivo=""))
        == "x [activo] enabled=true origin=global-discovery options={}"
    )
    assert (
        _linea_de_terminal(
            PluginTerminal(nombre="x", activo=False, motivo="", opciones={"a": 1})
        )
        == 'x [apagado] a=<integer> enabled=false origin=global-discovery options={"a":"<integer>"}'
    )
