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
from textual.widgets import OptionList

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.presentation.tui import TuiApp
from tests.multiagentg.test_tui_history import (
    _Caso,
    _hasta,
    _interfaz,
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
    await _hasta(
        caso,
        lambda: (
            list(caso.app.pendientes) == servidor.bandeja
            and caso.app._estado_de_abierta == servidor.estado
        ),
    )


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
            await caso.piloto.pause(0.3)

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
            await caso.piloto.pause(0.1)
            caso.app.action_aprobar()
            await caso.piloto.pause(0.3)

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
            caso.app.action_aprobar()
            await caso.piloto.pause(0.3)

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
            for _ in range(3):
                caso.app.action_refrescar()
                await caso.piloto.pause(0.1)

            caso.app.action_aprobar()
            await caso.piloto.pause(0.3)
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
            await caso.piloto.pause(0.3)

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
            await _hasta(caso, lambda: bool(servidor.respuestas))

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
            await caso.piloto.pause(0.3)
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
            await caso.piloto.pause(0.3)

            assert servidor.respuestas == []

    asyncio.run(paso())


# --- A tray that could not be read answers nothing ---------------------------------


def _rota() -> list[dict[str, Any]]:
    raise tui_client.ErrorTui(503, "la bandeja no contesta")


async def _leida_con_fallo(caso: _Caso) -> None:
    caso.app.action_refrescar()
    await _hasta(caso, lambda: "la bandeja no contesta" in caso.texto_plano())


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
            await caso.piloto.pause(0.3)
            assert servidor.respuestas == []

            # Once it is read again, keys answer again.
            monkeypatch.setattr(caso.cliente, "bandeja", lambda: list(bandeja))
            await _pintado(caso, servidor)
            await caso.piloto.pause(0.1)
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
            await caso.piloto.pause(0.1)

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
            await caso.piloto.pause(0.3)

            caso.app.action_aprobar()
            caso.app.action_denegar()
            await caso.piloto.pause(0.3)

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


def test_las_credenciales_se_tapan_y_la_orden_se_sigue_viendo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def paso() -> None:
        async with _interfaz() as caso:
            servidor = _Servidor(caso, monkeypatch)
            servidor.acciones = (
                _accion(
                    "a1",
                    command="curl https://yo:contrasena123@api.test "
                    "-H token=abcdefgh12345",
                ),
                # What looks like a secret never hides what would run.
                _accion("a2", command="echo token=x;rm${IFS}-rf${IFS}datos"),
                _accion("a3", command="echo \x1b[2Koculto"),
            )
            await _pintado(caso, servidor)

            texto = caso.texto_plano()
            assert "curl https://yo:" in texto and "api.test" in texto
            assert "contrasena123" not in texto and "abcdefgh12345" not in texto
            assert "rm${IFS}-rf${IFS}datos" in texto
            assert "\x1b" not in texto and "\\x1b[2Koculto" in texto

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
            await caso.piloto.pause(0.3)

            assert "rm -rf build" in caso.texto_plano()

    asyncio.run(paso())
