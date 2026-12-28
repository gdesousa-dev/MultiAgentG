"""Stopping a conversation reaches the program its tool is running.

The run loop interrupts the executor of the tool in flight, and the product puts
its own executors in front of the vendored one: any of them that does not pass
the interrupt on leaves the command running after the person has stopped it, and
the server waiting for it when it is closed.
"""

import asyncio
import importlib
import types

import pytest

from multiagentg.infrastructure.agent_server.headless import _vendor_on_path
from multiagentg.infrastructure.agent_server.media_limits import _CappedExecutor
from multiagentg.infrastructure.agent_server.runtime_settings import (
    DescargaInactiva,
    _EjecutorConTope,
)
from multiagentg.infrastructure.agent_server.terminal_params import (
    EjecutorDeParametros,
)

ENVOLTORIOS = {
    "images": lambda original: _CappedExecutor(original, ""),
    "output": lambda original: _EjecutorConTope(original, ""),
    "idle": lambda original: DescargaInactiva(original, ""),
    "parameters": lambda original: EjecutorDeParametros(original, None),
}


class _Terminal:
    def __init__(self) -> None:
        self.interrumpida = 0
        self._session: _Sesion | None = None

    def __call__(self, action, conversation=None):
        return action

    def interrupt(self) -> None:
        self.interrumpida += 1


@pytest.mark.parametrize("nombre", ENVOLTORIOS)
def test_each_executor_of_ours_passes_the_interrupt_on(nombre):
    terminal = _Terminal()

    ENVOLTORIOS[nombre](terminal).interrupt()

    assert terminal.interrumpida == 1


class _Sesion:
    """A session of the vendored terminal, with the shell alive or gone."""

    def __init__(self, codigo_de_salida: int | None) -> None:
        proceso = types.SimpleNamespace(poll=lambda: codigo_de_salida)
        self.terminal = types.SimpleNamespace(process=proceso)
        self.cerrada = False

    def close(self) -> None:
        self.cerrada = True


@pytest.mark.parametrize(("codigo", "cerrada"), [(None, False), (1, True)])
def test_a_command_after_the_shell_is_gone_finds_a_new_one(codigo, cerrada):
    """The interrupt that stops a command of PowerShell ends PowerShell too.

    The vendored terminal starts again the session it finds closed, and not the
    one whose shell has ended, which refuses every command from there on.
    """
    terminal = _Terminal()
    terminal._session = _Sesion(codigo)
    accion = types.SimpleNamespace(command="echo hello")

    # The way the product stacks them: the parameters go on the outside.
    EjecutorDeParametros(_CappedExecutor(terminal, ""), None)(accion)

    assert terminal._session.cerrada is cerrada


@pytest.mark.parametrize("nombre", ["images", "parameters"])
def test_a_tool_with_nothing_to_interrupt_is_left_alone(nombre):
    ENVOLTORIOS[nombre](lambda action, conversation=None: action).interrupt()


def test_closing_a_conversation_whose_run_ends_while_it_is_paused():
    """The run can finish, and drop its task, while `close` waits for the pause."""
    _vendor_on_path()
    module = importlib.import_module("openhands.agent_server.event_service")
    closed = []

    async def quiet():
        closed.append(True)

    async def scenario():
        service = module.EventService.__new__(module.EventService)
        ended = asyncio.Event()
        service._run_task = run = asyncio.create_task(ended.wait())
        loop = asyncio.get_running_loop()

        def drop_the_task():
            service._run_task = None
            ended.set()

        def pause():
            loop.call_soon_threadsafe(drop_the_task)
            asyncio.run_coroutine_threadsafe(ended.wait(), loop).result(5)

        service._conversation = types.SimpleNamespace(
            _arun_task=None, pause=pause, close=lambda: None
        )
        service._goal_loop_task = service._lease_task = service._lease = None
        service._explicit_interrupt_generation = 0
        service._pub_sub = service._stream_pub_sub = types.SimpleNamespace(close=quiet)

        await service.close()
        assert run.done()

    asyncio.run(scenario())
    assert closed == [True, True]
