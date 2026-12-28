"""What `mag tui` approves is what the person was looking at (P-112, P-123).

With the server asked off the screen's loop, keys are read while an answer is
out and while the screen changes under them. Neither a second key nor a list
that moved between the key and the send may answer something nobody has seen.

The app is the real one, headless; the routes are those of `ClienteFalso`.
"""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from textual.widgets import OptionList, RichLog

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.presentation.tui import TuiApp
from tests.multiagentg.test_tui_history import (
    _atendida,
    _Caso,
    _hasta,
    _interfaz,
    _quieto,
    _Retenida,
)

_ESPERA = "waiting_for_confirmation"
_UNA = {"id": "p1", "operacion": "borrar a.txt"}
_OTRA = {"id": "p2", "operacion": "borrar b.txt"}
_PREGUNTA = {"id": "q1", "operacion": "¿A o B?", "opciones": ["A", "B"]}
_SEGUNDA_PREGUNTA = {"id": "q2", "operacion": "¿C o D?", "opciones": ["C", "D"]}


def _accion(
    identificador: str, herramienta: str = "terminal", **argumentos: str
) -> tui_client.AccionPendiente:
    return tui_client.AccionPendiente(
        identificador, herramienta, tuple(argumentos.items())
    )


class _Servidor:
    """What the screen reads and what it is told, as the test sets it."""

    def __init__(self, caso: _Caso, monkeypatch: pytest.MonkeyPatch) -> None:
        self.estado = _ESPERA
        self.acciones: tuple[tui_client.AccionPendiente, ...] = (
            _accion("a1", command="echo hola"),
        )
        self.bandeja: list[dict[str, Any]] = []
        self.respuestas: list[tuple[Any, ...]] = []
        cliente = caso.cliente
        cliente.conversaciones_fijas = [{"id": "conv-A"}]
        monkeypatch.setattr(
            cliente, "conversacion", lambda _c: {"execution_status": self.estado}
        )
        monkeypatch.setattr(cliente, "acciones_pendientes", lambda _c: self.acciones)
        monkeypatch.setattr(cliente, "bandeja", lambda: list(self.bandeja))
        for ruta in ("responder", "aprobar", "denegar", "responder_pregunta"):
            monkeypatch.setattr(cliente, ruta, self._anotar(ruta))

    def _anotar(self, ruta: str) -> Callable[..., None]:
        def anotar(*argumentos: Any) -> None:
            self.respuestas.append((ruta, *argumentos))

        return anotar


async def _pintado(caso: _Caso, servidor: _Servidor) -> None:
    """The screen shows what the server says now."""
    caso.app.action_refrescar()
    await _quieto(caso)
    assert list(caso.app.pendientes) == servidor.bandeja
    assert caso.app._estado_de_abierta == servidor.estado


def _bandeja(caso: _Caso) -> OptionList:
    return caso.app.query_one("#bandeja", OptionList)


@pytest.mark.parametrize("accion", ["action_aprobar", "action_denegar"])
def test_dos_teclas_seguidas_contestan_una_sola_vez(
    accion: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            await _pintado(caso, servidor)

            getattr(caso.app, accion)()
            getattr(caso.app, accion)()
            await _quieto(caso)

            assert len(servidor.respuestas) == 1

    asyncio.run(paso())


def test_tras_contestar_no_se_contesta_hasta_leer_de_nuevo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            await _pintado(caso, servidor)
            # No read finishes from here on: the screen still says what it said.
            retenida = _Retenida({})
            monkeypatch.setattr(caso.cliente, "informacion", retenida)

            caso.app.action_aprobar()
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)
            await _hasta(caso, lambda: bool(retenida.llamadas))
            await _atendida(caso, lambda app: app.action_aprobar())

            assert len(servidor.respuestas) == 1
            retenida.soltar.set()

    asyncio.run(paso())


def test_una_lectura_empezada_antes_de_contestar_no_vuelve_a_abrir_la_respuesta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            await _pintado(caso, servidor)
            anterior = _Retenida({"execution_status": _ESPERA})
            posterior = _Retenida({"execution_status": "running"})
            monkeypatch.setattr(
                caso.cliente,
                "conversacion",
                lambda _c: posterior() if anterior.llamadas else anterior(),
            )
            caso.app.action_refrescar()
            await _hasta(caso, lambda: bool(anterior.llamadas))

            caso.app.action_aprobar()
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)
            servidor.acciones = (_accion("a2", command="echo otra"),)
            # The read started before the answer ends now, saying it waits; the
            # one after it has not ended.
            anterior.soltar.set()
            await _hasta(caso, lambda: bool(posterior.llamadas))
            await _atendida(caso, lambda app: app.action_aprobar())

            assert len(servidor.respuestas) == 1
            posterior.soltar.set()

    asyncio.run(paso())


def test_la_accion_ya_contestada_que_aun_se_ve_no_se_contesta_otra_vez(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server says `running` only once the agent is ready: until then it
    still says it waits, for the action already answered."""

    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            await _pintado(caso, servidor)
            caso.app.action_aprobar()
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)
            await _quieto(caso)
            for _ in range(3):
                caso.app.action_refrescar()
                await _quieto(caso)

            await _atendida(caso, lambda app: app.action_aprobar())
            assert len(servidor.respuestas) == 1

            # What it waits for now is another action, read and shown.
            servidor.acciones = (_accion("a2", command="echo otra"),)
            await _pintado(caso, servidor)
            caso.app.action_aprobar()
            await _hasta(caso, lambda: len(servidor.respuestas) == 2)

    asyncio.run(paso())


def test_si_lo_que_espera_ha_cambiado_no_se_manda_la_respuesta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            await _pintado(caso, servidor)
            # Another client answered, and the agent asks something else.
            servidor.acciones = (_accion("a2", command="echo otra"),)

            caso.app.action_aprobar()
            await _hasta(caso, lambda: "ha cambiado" in caso.texto_plano())

            assert servidor.respuestas == []

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("entrada", "pedir"),
    [
        (_UNA, lambda app: app.action_aprobar()),
        (_UNA, lambda app: app.action_denegar()),
        (_PREGUNTA, lambda app: app.action_opcion("1")),
    ],
)
def test_en_la_bandeja_dos_teclas_seguidas_contestan_una_sola_vez(
    entrada: dict[str, Any],
    pedir: Callable[[TuiApp], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [entrada]
            await _pintado(caso, servidor)

            pedir(caso.app)
            pedir(caso.app)
            await _quieto(caso)

            assert [r[1] for r in servidor.respuestas] == [entrada["id"]]

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("antes", "despues", "pedir"),
    [
        (_UNA, _OTRA, lambda app: app.action_aprobar()),
        (_UNA, _OTRA, lambda app: app.action_denegar()),
        (_PREGUNTA, _SEGUNDA_PREGUNTA, lambda app: app.action_opcion("1")),
    ],
)
def test_en_la_bandeja_se_contesta_lo_que_habia_al_pulsar(
    antes: dict[str, Any],
    despues: dict[str, Any],
    pedir: Callable[[TuiApp], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [antes]
            await _pintado(caso, servidor)

            pedir(caso.app)
            # The list moves before the worker of the key has had its turn.
            caso.app.pendientes = [despues]
            _bandeja(caso).highlighted = 0
            await _quieto(caso)

            assert [r[1] for r in servidor.respuestas] == [antes["id"]]

    asyncio.run(paso())


def test_la_seleccion_de_la_bandeja_sigue_a_su_entrada_y_no_a_su_sitio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.estado = "running"
            tercera = {"id": "p3", "operacion": "borrar c.txt"}
            servidor.bandeja = [_UNA, _OTRA, tercera]
            await _pintado(caso, servidor)
            _bandeja(caso).highlighted = 1

            servidor.bandeja = [_OTRA, tercera]
            await _pintado(caso, servidor)
            assert _bandeja(caso).highlighted == 0

            # The chosen one is gone: nothing is chosen in its place.
            servidor.bandeja = [tercera]
            await _pintado(caso, servidor)
            assert _bandeja(caso).highlighted is None
            await _pintado(caso, servidor)
            caso.app.action_aprobar()
            await _quieto(caso)
            assert servidor.respuestas == []

    asyncio.run(paso())


def test_sin_entrada_elegida_no_se_contesta_la_conversacion_en_su_lugar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [_UNA, _OTRA]
            await _pintado(caso, servidor)
            servidor.bandeja = [_OTRA]
            await _pintado(caso, servidor)

            caso.app.action_aprobar()
            await _quieto(caso)

            assert servidor.respuestas == []

    asyncio.run(paso())


# --- A tray that could not be read answers nothing ---------------------------------


def _rota() -> list[dict[str, Any]]:
    raise tui_client.ErrorTui(503, "la bandeja no contesta")


async def _leida_con_fallo(caso: _Caso) -> None:
    caso.app.action_refrescar()
    await _quieto(caso)
    assert "la bandeja no contesta" in caso.texto_plano()


@pytest.mark.parametrize(
    ("bandeja", "pedir"),
    [
        ([_UNA, _OTRA], lambda app: app.action_aprobar()),
        ([_UNA, _OTRA], lambda app: app.action_denegar()),
        ([_PREGUNTA], lambda app: app.action_opcion("1")),
        # Empty when last read: the conversation is not answered blind either.
        ([], lambda app: app.action_aprobar()),
    ],
)
def test_con_la_bandeja_sin_leer_no_se_contesta_nada(
    bandeja: list[dict[str, Any]],
    pedir: Callable[[TuiApp], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = bandeja
            await _pintado(caso, servidor)
            monkeypatch.setattr(caso.cliente, "bandeja", _rota)
            await _leida_con_fallo(caso)

            # What was on screen stays there.
            assert list(caso.app.pendientes) == bandeja
            pedir(caso.app)
            await _quieto(caso)
            assert servidor.respuestas == []

            # Once it is read again, keys answer again.
            monkeypatch.setattr(caso.cliente, "bandeja", lambda: list(bandeja))
            await _pintado(caso, servidor)
            pedir(caso.app)
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)

    asyncio.run(paso())


def test_un_fallo_de_lectura_no_elige_otra_entrada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [_UNA, _OTRA]
            await _pintado(caso, servidor)
            # The chosen one goes: nothing is chosen.
            servidor.bandeja = [_OTRA]
            await _pintado(caso, servidor)
            assert _bandeja(caso).highlighted is None

            monkeypatch.setattr(caso.cliente, "bandeja", _rota)
            await _leida_con_fallo(caso)
            monkeypatch.setattr(caso.cliente, "bandeja", lambda: list(servidor.bandeja))
            await _pintado(caso, servidor)

            assert _bandeja(caso).highlighted is None

    asyncio.run(paso())


# --- Nothing is answered that was not shown ----------------------------------------


def test_esperando_sin_acciones_no_hay_nada_que_contestar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.acciones = ()
            caso.app.action_refrescar()
            await _quieto(caso)

            caso.app.action_aprobar()
            caso.app.action_denegar()
            await _quieto(caso)

            assert servidor.respuestas == []
            assert caso.app._estado_de_abierta != _ESPERA

    asyncio.run(paso())


def test_lo_que_espera_se_ensena_antes_de_poder_contestarlo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.acciones = (
                _accion("a1", command="rm -rf build"),
                _accion("a2", herramienta="file_editor", path="notas.txt"),
            )
            await _pintado(caso, servidor)

            texto = caso.texto_plano()
            for visto in ("terminal", "rm -rf build", "file_editor", "notas.txt"):
                assert visto in texto

            # What it waits for changes: it is said again before an answer.
            servidor.acciones = (_accion("a3", command="git push"),)
            await _pintado(caso, servidor)
            await _hasta(caso, lambda: "git push" in caso.texto_plano())
            caso.app.action_aprobar()
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)

    asyncio.run(paso())


def _sin_espacios(texto: str) -> str:
    """Wrapping splits and indents lines: what is compared is every other sign."""
    return "".join(texto.split())


@pytest.mark.parametrize(
    ("herramienta", "nombre", "valor"),
    [
        # What looks like a credential may be what runs.
        ("terminal", "command", "TOKEN= programa --borra"),
        ("terminal", "command", "token=\nprograma --borra"),
        ("terminal", "command", "$token=Remove-Item datos"),
        ("terminal", "command", "echo token=x;rm${IFS}-rf${IFS}datos"),
        (
            "terminal",
            "command",
            "curl https://yo:contrasena123@api.test -H token=abcdefgh12345",
        ),
        ("file_editor", "path", "C:/claves/secret=produccion.yaml"),
        ("browser", "url", "http://api_key:8080/token=abcdefgh12345"),
        # However long, and whatever the argument is called.
        ("python", "code", "x = 1; " * 600 + "borra_todo(); " + "y = 2; " * 600),
        ("apply_patch", "patch", "+a\n" * 900 + "+borra_todo()\n" + "+b\n" * 900),
        ("mcp_sql", "consulta", "select 1; " * 400 + "drop table t; " + "-- " * 900),
    ],
    ids=[
        "asignacion-y-orden",
        "asignacion-y-otra-linea",
        "variable-y-cmdlet",
        "orden-escondida",
        "url-con-clave",
        "ruta",
        "host-y-puerto",
        "code-largo",
        "patch-largo",
        "mcp-largo",
    ],
)
def test_lo_que_se_va_a_permitir_se_ensena_entero_y_tal_cual(
    herramienta: str, nombre: str, valor: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.acciones = (_accion("a1", herramienta, **{nombre: valor}),)
            await _pintado(caso, servidor)

            visto = _sin_espacios(caso.texto())
            assert _sin_espacios(f"{nombre}: {valor}") in visto

    asyncio.run(paso())


def test_las_secuencias_de_control_y_el_marcado_se_ven_y_no_se_interpretan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.acciones = (
                _accion("a1", command="echo \x1b[2Koculto\r\x08\u202efin"),
                _accion("a2", command="echo [bold]x[/bold] [/] [@click=app.quit]y"),
                # A name cannot pass for a line of the screen either.
                _accion("a3", herramienta="mcp\nfalsa", **{"n\nm": "v"}),
            )
            await _pintado(caso, servidor)

            texto = caso.texto()
            assert not set(texto) & {"\x1b", "\r", "\x08", "\u202e"}
            assert "echo \\x1b[2Koculto\\r\\x08\\u202efin" in texto
            assert "echo [bold]x[/bold] [/] [@click=app.quit]y" in texto
            assert "\n      falsa" in texto and "\n      m: v" in texto

    asyncio.run(paso())


def _filas(bandeja: OptionList) -> str:
    """The tray as it is drawn, one line of the screen after another."""
    return "\n".join(
        "".join(segmento.text for segmento in bandeja.render_line(fila))
        for fila in range(bandeja.size.height)
    )


def _larga(final: str = "&& rm -rf final") -> str:
    return "echo [bold]x[/bold] [/] " + "a " * 600 + "\x1b[2K " + final


def _dicho(operacion: str) -> str:
    return _sin_espacios(operacion.replace("\x1b", "\\x1b"))


def test_la_operacion_elegida_se_escribe_entera_y_la_fila_la_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            operacion = _larga()
            servidor.bandeja = [{"id": "p1", "operacion": operacion}]
            await _pintado(caso, servidor)

            assert _dicho(operacion) in _sin_espacios(caso.texto())
            fila = _sin_espacios(_filas(_bandeja(caso)))
            assert "rm-rffinal" not in fila and "transcripción" in fila
            assert "echo[bold]x[/bold][/]" in fila

            caso.app.action_aprobar()
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)

    asyncio.run(paso())


@pytest.mark.parametrize(
    ("segunda", "pedir"),
    [
        (_OTRA, lambda app: app.action_aprobar()),
        (_OTRA, lambda app: app.action_denegar()),
        (_SEGUNDA_PREGUNTA, lambda app: app.action_opcion("2")),
    ],
)
def test_una_entrada_recien_elegida_no_se_contesta_antes_de_escribirla(
    segunda: dict[str, Any],
    pedir: Callable[[TuiApp], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [_UNA, segunda]
            await _pintado(caso, servidor)

            # Chosen and answered before the screen has had its turn.
            _bandeja(caso).highlighted = 1
            pedir(caso.app)
            await _quieto(caso)
            assert servidor.respuestas == []
            assert segunda["operacion"] in caso.texto()

            pedir(caso.app)
            await _hasta(caso, lambda: len(servidor.respuestas) == 1)
            assert servidor.respuestas[0][1] == segunda["id"]

    asyncio.run(paso())


def test_si_la_entrada_elegida_cambia_se_vuelve_a_escribir_antes_de_contestarla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [{"id": "p1", "operacion": _larga("&& ls")}]
            await _pintado(caso, servidor)

            # Same id and same summary: only what is past it changes.
            operacion = _larga("&& rm -rf otra")
            servidor.bandeja = [{"id": "p1", "operacion": operacion}]
            await _pintado(caso, servidor)

            assert _dicho(operacion) in _sin_espacios(caso.texto())

    asyncio.run(paso())


def test_las_opciones_de_una_pregunta_se_escriben_enteras(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            opciones = ["no " * 100 + "nada", "sí " * 100 + "borra [todo]"]
            servidor.bandeja = [
                {"id": "q1", "operacion": "¿cuál?", "opciones": opciones}
            ]
            await _pintado(caso, servidor)

            visto = _sin_espacios(caso.texto())
            for numero, opcion in enumerate(opciones, 1):
                assert _sin_espacios(f"[{numero}] {opcion}") in visto

    asyncio.run(paso())


def test_una_bandeja_que_no_cambia_no_se_reconstruye_ni_se_repite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            entradas = [
                {"id": f"p{n}", "operacion": f"borrar {n}", "caduca_en_s": 90}
                for n in range(30)
            ]
            servidor.bandeja = entradas
            await _pintado(caso, servidor)
            bandeja = _bandeja(caso)
            bandeja.scroll_to(y=10, animate=False)
            await _hasta(caso, lambda: bandeja.scroll_y == 10)
            reconstrucciones = []
            monkeypatch.setattr(
                bandeja, "clear_options", lambda: reconstrucciones.append(1)
            )

            # Only the countdown moves.
            servidor.bandeja = [{**e, "caduca_en_s": 89} for e in entradas]
            await _pintado(caso, servidor)

            assert reconstrucciones == []
            assert bandeja.scroll_y == 10
            assert "89s" in _filas(bandeja)
            assert caso.texto().count("borrar 0") == 1

    asyncio.run(paso())


def test_si_la_pantalla_se_borra_la_entrada_elegida_se_vuelve_a_escribir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.bandeja = [_UNA]
            mensajes = [{"role": "user", "text": f"linea {n}"} for n in range(3)]
            monkeypatch.setattr(
                caso.cliente, "transcripcion", lambda _c: list(mensajes)
            )
            await _pintado(caso, servidor)
            del mensajes[1:]
            await _pintado(caso, servidor)
            await _hasta(caso, lambda: "linea 2" not in caso.texto())
            await _quieto(caso)

            assert _UNA["operacion"] in caso.texto()

    asyncio.run(paso())


def test_en_una_terminal_estrecha_nada_queda_fuera_por_el_lado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz(size=(80, 24)) as caso:
            servidor = _Servidor(caso, monkeypatch)
            valor = "echo " + "a" * 200 + " && rm -rf final"
            servidor.acciones = (_accion("a1", command=valor),)
            await _pintado(caso, servidor)

            registro = caso.app.query_one("#transcripcion", RichLog)
            visibles = registro.scrollable_content_region.width
            assert all(tira.cell_length <= visibles for tira in registro.lines)
            assert _sin_espacios(valor) in _sin_espacios(caso.texto())

    asyncio.run(paso())


def test_una_orden_larga_se_ensena_entera(monkeypatch: pytest.MonkeyPatch) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            larga = "echo " + "a " * 3000 + "&& rm -rf final"
            servidor.acciones = (_accion("a1", command=larga),)
            await _pintado(caso, servidor)

            assert "rm -rf final" in caso.texto_plano()

    asyncio.run(paso())


def test_si_la_pantalla_se_borra_lo_que_espera_se_vuelve_a_ensenar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.acciones = (_accion("a1", command="rm -rf build"),)
            mensajes = [{"role": "user", "text": f"linea {n}"} for n in range(3)]
            monkeypatch.setattr(
                caso.cliente, "transcripcion", lambda _c: list(mensajes)
            )
            await _pintado(caso, servidor)
            # The conversation gets shorter: the log is drawn again.
            del mensajes[1:]
            await _pintado(caso, servidor)

            assert "rm -rf build" in caso.texto_plano()

    asyncio.run(paso())


@pytest.mark.parametrize("granted", [True, False])
def test_always_grants_before_accepting_and_sends_nothing_when_refused(
    granted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def step() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)

            def grant(conversation: str) -> None:
                if not granted:
                    raise tui_client.ErrorTui(404, "nothing to grant there")
                servidor.respuestas.append(("permitir_siempre", conversation))

            monkeypatch.setattr(caso.cliente, "permisos_ofrecidos", lambda _c: [])
            monkeypatch.setattr(caso.cliente, "permitir_siempre", grant)
            await _pintado(caso, servidor)

            caso.app.action_siempre()
            await _quieto(caso)

            assert [sent[0] for sent in servidor.respuestas] == (
                ["permitir_siempre", "responder"] if granted else []
            )

    asyncio.run(step())
