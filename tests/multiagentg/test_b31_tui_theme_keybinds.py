"""The terminal interface reads the theme and the keybind map it declares (B-31).

`mag tui` has drawn the same product the canvas draws since B-31's first half,
over the same server. What was missing is the part of its parity row that makes
an appearance configurable: the theme and the keybind map the terminal READS
from `prefs.toml`, instead of the palette and the keys this revision happens to
hardcode.

What is proved here, and with what:

- with a REAL server —`create_app` raised over uvicorn on a loopback port, the
  same mount `mag server` opens, answered over real HTTP— and the REAL client
  of the terminal (`tui_client.ClienteTui`), the theme declared in
  `appearance.theme` is the one the screen is drawn with, and the combos
  declared in `shortcuts` open what the defaults open: the configured
  `command_menu` opens the command menu —and the framework's own key for it
  stops answering— and the configured `toggle_theme` toggles the palette in
  force;
- the terminal's own keys survive the map: the bindings a chat in a terminal has
  always had are still bound once the map is applied;
- a `prefs.toml` that cannot be read leaves the defaults in force instead of
  closing the terminal, the same side the terminal plugins list takes.

Everything false is marked as false. The brain is FAKE —a profile whose
`base_url` points at the discard port, 127.0.0.1:9, and whose file says so in
its name and its comment— and it is never called: reading configuration and
painting a screen ask the server nothing that reaches a model. Nothing here
opens a second server or a second reader: the theme and the map are read with
`mag_api.leer_prefs`, the reader the gate and the interface already use.
"""

import asyncio
import contextlib
import socket
import threading
from pathlib import Path

import httpx
import pytest
from textual.color import Color
from textual.command import CommandPalette
from textual.containers import Vertical
from textual.theme import BUILTIN_THEMES
from textual.widgets import Input, OptionList, RichLog

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.presentation import tui

#: The token this probe talks to the server with. It is the token the app is
#: mounted with, so it is a value of this file and never a user's one.
TOKEN = "b31-token-de-la-prueba"

#: FAKE brain: `base_url` is the discard port, with nothing behind it. No model
#: call is ever made in this file —only configuration is read and the screen is
#: painted— and the profile says in its own name and its model that it is a
#: fixture.
CEREBRO_FALSO = """\
default_profile = "falso-de-b31"

[[profiles]]
name = "falso-de-b31"
kind = "local"
band = "B"
base_url = "http://127.0.0.1:9/v1"
model = "modelo-falso-de-la-prueba-b31"
api_key_env = ""
"""


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _esperar(url: str, plazo: float = 90.0) -> None:
    """Wait for the CONTENT the server answers, never for a fixed time."""
    import time

    fin = time.monotonic() + plazo
    while time.monotonic() < fin:
        try:
            if httpx.get(url, timeout=3, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise AssertionError(f"el servidor no contestó en {url}")


@contextlib.contextmanager
def servidor_real(carpeta: Path):
    """A REAL server of this product, over a loopback port, with its app raised.

    The same mount `mag server` opens (`create_app`), raised by uvicorn on a port
    of its own and asked over real HTTP: no test client, no fake transport.
    """
    import uvicorn

    puerto = _puerto_libre()
    app = create_app(
        auth_token=TOKEN,
        conversations_path=carpeta / "conversations",
        workspace_path=carpeta / "workspace",
    )
    servidor = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning")
    )
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    try:
        _esperar(f"http://127.0.0.1:{puerto}/api/server_info")
        yield f"http://127.0.0.1:{puerto}"
    finally:
        servidor.should_exit = True
        servidor.force_exit = True
        hilo.join(timeout=20)


@contextlib.contextmanager
def terminal(base: str, estado: Path):
    """The terminal, with the REAL client, closed on the way out.

    The client keeps a connection pool: leaving it open is a socket the process
    keeps until it dies, and the suite treats a warning as a failure.
    """
    cliente = tui_client.ClienteTui(base, TOKEN)
    try:
        yield tui.TuiApp(cliente, directorio=str(estado))
    finally:
        cliente.close()


@pytest.fixture
def estado(tmp_path: Path, monkeypatch) -> Path:
    """A state folder of its own: the FAKE brain, and no configuration yet.

    The two variables the product fixes in the environment of a server it starts
    (P-131) are declared here so they cannot survive the test: the reader of the
    theme and the map is the product's own, and its folder is this one.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setenv("OH_SECRET_KEY", "clave-falsa-de-la-prueba-b31")
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(tmp_path / "agente"))
    (tmp_path / "brains.toml").write_text(CEREBRO_FALSO, encoding="utf-8")
    return tmp_path


def _prefs(estado: Path, texto: str) -> None:
    estado.joinpath("prefs.toml").write_text(texto, encoding="utf-8")


def _texto_de_transcripcion(app: tui.TuiApp) -> str:
    """What the transcript says, as plain text: the screen's own answer."""
    transcripcion = app.query_one("#transcripcion", RichLog)
    return "\n".join(linea.text for linea in transcripcion.lines)


def _color_del_borde(app: tui.TuiApp) -> Color:
    """The color the theme resolves for a widget of the screen, seen for real.

    The lateral's border is `solid $primary`, so the color the theme resolves it
    to IS the palette the screen is drawn with: the dark palette's primary and
    the light one are different colors, and this reads the one in force.
    """
    lateral = app.query_one("#lateral", Vertical)
    return lateral.styles.border.right[1]


def _paleta_abierta(app: tui.TuiApp) -> bool:
    return any(isinstance(pantalla, CommandPalette) for pantalla in app.screen_stack)


async def _servidor_contestando(pilot, app: tui.TuiApp, limite: int = 200) -> None:
    """Wait until the real server has answered: the sub-title carries its base.

    The screen refreshes from the server every second on its own, and the
    subtitle is set by that first answer. Waiting for that content —and not for
    a number of seconds— is what makes this test a measurement and not a nap.
    """
    for _ in range(limite):
        await pilot.pause(0.05)
        if app.sub_title:
            return
    raise AssertionError("el servidor no contestó desde la terminal")


async def _hasta(pilot, condicion, limite: int = 80) -> bool:
    for _ in range(limite):
        await pilot.pause(0.05)
        if condicion():
            return True
    return condicion()


def test_the_declared_theme_is_the_one_the_screen_is_drawn_with(estado):
    """`appearance.theme = "light"` is drawn as the light palette, not the dark.

    The theme is read with the product's own reader and applied to the screen,
    so the declared value and the palette in force are the same fact seen twice.
    """
    _prefs(estado, '[appearance]\ntheme = "light"\n')

    with servidor_real(estado) as base, terminal(base, estado) as app:

        async def caso() -> tuple[str, Color]:
            # The theme is applied when the terminal opens, before any screen:
            # a screen drawn first and repainted later would show the wrong
            # palette for a frame.
            assert app.theme == tui.TEMA_CLARO
            async with app.run_test(size=(120, 40)) as pilot:
                await _servidor_contestando(pilot, app)
                return app.theme, _color_del_borde(app)

        tema, borde = asyncio.run(caso())
        assert tema == tui.TEMA_CLARO
        # Not the name only: the color the screen resolves for its own border IS
        # the palette in force, and the light palette's primary is its own.
        assert borde == Color.parse(BUILTIN_THEMES[tui.TEMA_CLARO].primary)


def test_the_dark_theme_and_the_default_are_the_dark_palette(estado):
    """What the declaration says dark —or nothing— is the dark palette."""
    _prefs(estado, '[appearance]\ntheme = "dark"\n')
    with servidor_real(estado) as base, terminal(base, estado) as app:

        async def caso() -> tuple[str, Color]:
            async with app.run_test(size=(120, 40)) as pilot:
                await _servidor_contestando(pilot, app)
                return app.theme, _color_del_borde(app)

        tema, borde = asyncio.run(caso())
        assert tema == tui.TEMA_OSCURO
        assert borde == Color.parse(BUILTIN_THEMES[tui.TEMA_OSCURO].primary)


def test_auto_is_the_terminal_own_background(estado, monkeypatch):
    """`auto` resolves the way the interface does, with what the terminal says.

    A terminal with a light background gets the light palette and one with a
    dark background the dark one; a terminal that says nothing keeps the
    product's own default, which is the dark side.
    """
    claro = {"COLORFGBG": "0;15"}  # foreground 0, background 15: white background
    oscuro = {"COLORFGBG": "15;0"}
    mudo = {"COLORFGBG": ""}
    assert tui.tema_de_textual("auto", claro) == tui.TEMA_CLARO
    assert tui.tema_de_textual("auto", oscuro) == tui.TEMA_OSCURO
    assert tui.tema_de_textual("auto", mudo) == tui.TEMA_OSCURO
    assert tui.tema_de_textual("auto", {"COLORFGBG": "white;black"}) == tui.TEMA_OSCURO
    assert tui.tema_de_textual("auto", {"COLORFGBG": "black;white"}) == tui.TEMA_CLARO
    assert tui.tema_de_textual("dark", claro) == tui.TEMA_OSCURO
    assert tui.tema_de_textual("light", mudo) == tui.TEMA_CLARO


def test_the_map_key_opens_what_the_default_one_opens(estado):
    """The configured `command_menu` opens the menu the default one opens.

    The framework adds a key of its own for the command palette. The map
    REPLACES it: with `command_menu = "ctrl+j"`, `ctrl+j` opens the palette and
    `ctrl+p` —the framework's default— stops answering, so there is ONE key for
    the menu and it is the one written in `prefs.toml`.
    """
    _prefs(
        estado,
        '[shortcuts]\ncommand_menu = "ctrl+j"\ntoggle_theme = "alt+t"\n',
    )

    with servidor_real(estado) as base, terminal(base, estado) as app:

        async def caso() -> tuple[bool, bool, bool]:
            async with app.run_test(size=(120, 40)) as pilot:
                await _servidor_contestando(pilot, app)
                # The framework's own key is gone, and the terminal's own keys
                # are still there: the map replaces one key, it does not clear
                # the interface.
                ligadas = set(app.active_bindings)
                assert "ctrl+p" not in ligadas
                assert {"ctrl+j", "alt+t", "ctrl+r", "ctrl+n", "ctrl+q"} <= ligadas
                await pilot.press("ctrl+p")
                await pilot.pause(0.1)
                con_la_del_framework = _paleta_abierta(app)
                await pilot.press("ctrl+j")
                abierta = await _hasta(pilot, lambda: _paleta_abierta(app))
                return con_la_del_framework, abierta, _paleta_abierta(app)

        framework, con_la_configurada, sigue = asyncio.run(caso())
        assert framework is False
        assert con_la_configurada is True
        assert sigue is True


def test_the_map_theme_key_toggles_the_palette_in_force(estado):
    """The configured `toggle_theme` toggles the palette the screen uses.

    The same toggle the interface's key does: the palette in force changes, and
    the declared configuration is not rewritten from the screen.
    """
    _prefs(
        estado,
        '[appearance]\ntheme = "light"\n\n[shortcuts]\ntoggle_theme = "alt+t"\n',
    )

    with servidor_real(estado) as base, terminal(base, estado) as app:

        async def caso() -> tuple[str, str, Color, Color]:
            async with app.run_test(size=(120, 40)) as pilot:
                await _servidor_contestando(pilot, app)
                antes = app.theme
                claro = _color_del_borde(app)
                await pilot.press("alt+t")
                await _hasta(pilot, lambda: app.theme == tui.TEMA_OSCURO)
                return antes, app.theme, claro, _color_del_borde(app)

        antes, despues, borde_claro, borde_oscuro = asyncio.run(caso())
        assert (antes, despues) == (tui.TEMA_CLARO, tui.TEMA_OSCURO)
        assert borde_claro == Color.parse(BUILTIN_THEMES[tui.TEMA_CLARO].primary)
        assert borde_oscuro == Color.parse(BUILTIN_THEMES[tui.TEMA_OSCURO].primary)


def test_the_screen_keeps_working_over_the_real_server(estado):
    """The whole surface still runs, with the map and the theme applied.

    The lists, the message box and the refresh from the server are the terminal
    as it was: reading configuration adds the theme and two keys, and nothing
    else about the screen moves. One mode is what this product has —the audit
    row speaks of two because the reference has two— and it is this one.
    """
    _prefs(
        estado,
        '[appearance]\ntheme = "light"\n\n[shortcuts]\ncommand_menu = "ctrl+j"\n',
    )

    with servidor_real(estado) as base, terminal(base, estado) as app:

        async def caso() -> tuple[str, str, frozenset[str], bool, bool, bool]:
            async with app.run_test(size=(120, 40)) as pilot:
                await _servidor_contestando(pilot, app)
                ligadas = frozenset(app.active_bindings)
                entrada = app.query_one("#entrada", Input)
                enfocada = app.focused is entrada or app.focused is None
                listas = [
                    app.query_one(f"#{id_}", OptionList)
                    for id_ in ("conversaciones", "bandeja", "plugins")
                ]
                pintadas = all(lista.options is not None for lista in listas)
                # `ctrl+n` runs the screen's own action over the real server:
                # the answer is a line on the transcript, which is the terminal
                # working and not failing.
                await pilot.press("ctrl+n")
                creada = await _hasta(
                    pilot, lambda: "conversación" in _texto_de_transcripcion(app)
                )
                # The number keys of a question still answer when the tray has
                # the focus (P-123): the same key that is part of the message
                # while the cursor is in the box is the option's key once the
                # tray is chosen.
                app.query_one("#bandeja", OptionList).focus()
                await pilot.pause(0.05)
                await pilot.press("1")
                numero = await _hasta(
                    pilot,
                    lambda: "nada que responder" in _texto_de_transcripcion(app),
                )
                return (
                    app.sub_title,
                    app.theme,
                    ligadas,
                    (enfocada and pintadas),
                    creada,
                    numero,
                )

        subtitulo, tema, ligadas, en_pie, creada, numero = asyncio.run(caso())
        assert "127.0.0.1" in subtitulo  # the real server answered
        assert tema == tui.TEMA_CLARO
        # The configured key and the ones a chat in a terminal has always had:
        # the map adds its own and takes nothing away. (The number keys do not
        # answer here because a message box consumes them while it has the
        # cursor; they are proven with the tray focused, above.)
        assert {
            "ctrl+j",
            "ctrl+r",
            "ctrl+n",
            "ctrl+a",
            "ctrl+d",
            "ctrl+q",
        } <= set(ligadas)
        assert en_pie is True
        assert creada is True
        assert numero is True


def test_a_file_that_cannot_be_read_leaves_the_defaults_in_force(estado):
    """A `prefs.toml` that cannot be parsed does not close the terminal.

    The same side the terminal plugins list takes: the terminal's own
    configuration has to survive what a file says, so the defaults govern and
    the terminal opens.
    """
    _prefs(estado, "[appearance\nthis is not toml\n")

    with servidor_real(estado) as base, terminal(base, estado) as app:
        config = tui.config_de_tui(str(estado))
        assert config.tema == "dark"
        assert config.atajos == {
            "command_menu": "ctrl+k",
            "toggle_theme": "ctrl+shift+l",
        }

        async def caso() -> str:
            async with app.run_test(size=(120, 40)) as pilot:
                await _servidor_contestando(pilot, app)
                return app.theme

        assert asyncio.run(caso()) == tui.TEMA_OSCURO


def test_a_combo_the_terminal_already_uses_is_left_alone():
    """A combo the terminal already binds is left alone by the map.

    The map may re-key an action; it cannot take away the one that approves a
    confirmation in the middle of a turn, because a key that stops existing is
    not a keyboard. When the map names a combo already in use, what the map
    declares stands and the terminal's own key survives it.
    """
    propias = list(tui.TuiApp.BINDINGS)
    del_mapa = tui._ligaduras_del_mapa({"command_menu": "ctrl+r"}, propias)

    # Nothing is added and nothing is removed: `ctrl+r` keeps the action it has.
    assert [b.action for b in del_mapa] == [b.action for b in propias]
    assert [b.key for b in del_mapa if b.key == "ctrl+r"] == ["ctrl+r"]
    assert [b.action for b in del_mapa if b.key == "ctrl+r"] == ["refrescar"]


def test_an_action_the_schema_does_not_publish_is_ignored():
    """A name the schema does not publish is not bound to nothing."""
    del_mapa = tui._ligaduras_del_mapa(
        {"tecla_magica": "f1"}, list(tui.TuiApp.BINDINGS)
    )

    assert [b.key for b in del_mapa] == [b.key for b in tui.TuiApp.BINDINGS]


def test_the_map_is_read_with_the_project_layer_over_it(estado):
    """A project's own layer wins for what it declares (P-120).

    The reader is the product's own, so a theme declared in a project's
    `.mag/prefs.toml` governs that project's terminal and the state folder keeps
    what the project does not name.
    """
    _prefs(estado, '[appearance]\ntheme = "dark"\n')
    proyecto = estado / "proyecto"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "prefs.toml").write_text(
        '[appearance]\ntheme = "light"\n', encoding="utf-8"
    )

    assert tui.config_de_tui(str(proyecto)).tema == "light"
    assert tui.config_de_tui(str(estado)).tema == "dark"
