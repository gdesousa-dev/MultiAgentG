"""SIGPROF and SIGUSR1 from the server's loop, the same on every platform."""

import asyncio
import signal
import threading
from typing import Any

from multiagentg.infrastructure.diagnostics import signals


class Signals:
    """The `signal` module of a system that has both."""

    SIGPROF = 27
    SIGUSR1 = 10

    def __init__(self) -> None:
        self.handlers: dict[int, Any] = {27: "earlier-prof", 10: None}

    def signal(self, number, handler):
        earlier = self.handlers[number]
        self.handlers[number] = handler
        return earlier


def test_a_signal_only_wakes_the_loop_and_handlers_return():
    api = Signals()
    asked: list[str] = []

    async def ask(kind):
        asked.append(kind)

    async def run():
        async with signals.installed(ask, api=api):
            api.handlers[api.SIGPROF](api.SIGPROF, None)
            api.handlers[api.SIGUSR1](api.SIGUSR1, None)
            # Nothing happens inside the handler.
            assert asked == []
            for _ in range(3):
                await asyncio.sleep(0)

    asyncio.run(run())

    assert asked == ["cpu", "heap"]
    assert api.handlers == {27: "earlier-prof", 10: signal.SIG_DFL}


def test_nothing_is_installed_away_from_the_main_thread_or_without_signals():
    api = Signals()
    before = dict(api.handlers)

    async def ask(kind):
        raise AssertionError(kind)

    async def run(given):
        async with signals.installed(ask, api=given):
            assert api.handlers == before

    thread = threading.Thread(target=asyncio.run, args=(run(api),))
    thread.start()
    thread.join()
    asyncio.run(run(object()))

    assert api.handlers == before
