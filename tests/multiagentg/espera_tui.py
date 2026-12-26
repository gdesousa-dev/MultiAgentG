"""Waiting for the terminal's own work, instead of sleeping and hoping.

The screen reads the server every second and answers on threads of its own. A
test that sleeps a fixed time, or counts what a tick of that timer may add to,
passes or fails with the load of the machine. Here the timer is silenced, so
every read of a test is one it asked for, and what is waited for is the end of
the work the screen started, with the shared deadline as the safety net.
"""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from textual.app import App
from textual.pilot import Pilot

from tests.multiagentg.plazos import PLAZO_HOLGADO_S


@contextmanager
def sin_temporizador() -> Iterator[None]:
    """A terminal mounted inside never gets a tick of its periodic refresh."""
    with pytest.MonkeyPatch.context() as parche:
        parche.setattr("multiagentg.presentation.tui.REFRESCO_S", 24 * 3600.0)
        yield


async def hasta(piloto: Pilot[Any], condicion: Callable[[], object]) -> None:
    limite = time.monotonic() + PLAZO_HOLGADO_S
    while not condicion() and time.monotonic() < limite:
        await piloto.pause(0.01)
    assert condicion()


async def quieto(app: App[Any], piloto: Pilot[Any]) -> None:
    """Every key and message has been handled and every piece of work they
    started has had its outcome. Not for a test that holds a route back."""
    await piloto.pause()
    await hasta(piloto, lambda: all(trabajo.is_finished for trabajo in app.workers))
    await piloto.pause()
