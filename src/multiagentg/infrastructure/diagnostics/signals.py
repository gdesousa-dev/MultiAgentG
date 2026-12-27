"""SIGPROF and SIGUSR1 ask the running server for a capture.

Layer: infrastructure. The handler only wakes the server's loop: no file, log,
check or lock. What a capture needs happens on the loop, as for a request.
Without these signals, or away from the main thread, nothing is installed and
the route and the command are the way.
"""

import asyncio
import contextlib
import signal
import threading
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

#: Signal name and the capture it asks for.
KINDS = (("SIGPROF", "cpu"), ("SIGUSR1", "heap"))


@contextlib.asynccontextmanager
async def installed(
    ask: Callable[[str], Coroutine[Any, Any, None]], *, api: Any = signal
) -> AsyncIterator[None]:
    """Both signals ask `ask` while the block lasts; the earlier handlers return."""
    wanted = {
        number: kind
        for name, kind in KINDS
        if (number := getattr(api, name, None)) is not None
    }
    if threading.current_thread() is not threading.main_thread() or not wanted:
        yield
        return
    loop = asyncio.get_running_loop()
    running: set[asyncio.Task] = set()

    def enqueue(kind: str) -> None:
        task = loop.create_task(ask(kind))
        running.add(task)
        task.add_done_callback(running.discard)

    def handle(number: int, frame: object) -> None:
        loop.call_soon_threadsafe(enqueue, wanted[number])

    earlier = {number: api.signal(number, handle) for number in wanted}
    try:
        yield
    finally:
        for number, handler in earlier.items():
            api.signal(number, signal.SIG_DFL if handler is None else handler)
        for task in list(running):
            task.cancel()
