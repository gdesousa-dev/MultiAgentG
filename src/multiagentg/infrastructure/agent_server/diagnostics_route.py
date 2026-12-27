"""`POST /api/debug/heap-dump`, `.../cpu-profile`, their signals and the admission the log export shares.

Layer: infrastructure. Authentication first, then the opt-in, then the residency
check, and only then the filesystem and the producer. Errors say a bounded
reason and never a value, a path or an exception's text.
"""

import asyncio
import contextlib
import functools
import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from multiagentg.infrastructure.agent_server import diagnostics_sources, mag_api
from multiagentg.infrastructure.diagnostics import (
    cpu,
    heap,
    policy,
    publish,
    signals,
)
from multiagentg.infrastructure.logs import bitacora

_LOG = logging.getLogger("multiagentg.agent_server")

#: The wall clock of the file names, replaced by the tests.
clock: Callable[[], float] = time.time

RUNNING = "capture-already-running"

#: Kind: extension of its file and name of its format.
KINDS = {"heap": ("heap.json", heap.FORMAT), "cpu": ("cpuprofile", cpu.FORMAT)}


def admit(app, *, export: bool = False) -> None:
    """403 unless capture is opted into and no secret is resident.

    `export` is the log export, which keeps working with provider keys resident.
    """
    try:
        if not policy.enabled_in_force(sections=mag_api.seccion_en_capas):
            raise HTTPException(403, "diagnostics are not enabled")
        names = diagnostics_sources.provider_names() if export else None
        policy.admit(diagnostics_sources.snapshot(app), provider_names=names)
    except policy.DiagnosticPolicyError as exc:
        raise HTTPException(403, str(exc)) from None
    except policy.ResidencyRefused as exc:
        raise HTTPException(403, f"residency refused: {exc}") from None


def written(requested: str | None, name: str, produce: Callable[[], bytes]) -> Path:
    """What `produce` gives, published as `name`, with the refusals as statuses."""
    try:
        directory = publish.prepare(requested)
        return publish.publish(directory, name, produce())
    except publish.DirectoryRefused as exc:
        raise HTTPException(400, str(exc)) from None
    except publish.Collision:
        raise HTTPException(409, "a capture with this name already exists") from None
    except Exception as exc:
        _LOG.warning("diagnostic capture failed: %s", type(exc).__name__)
        raise HTTPException(500, "the capture failed") from None


class Captures:
    """One capture of each kind at a time."""

    def __init__(self) -> None:
        self.running: set[str] = set()
        #: Set when the server stops: the sampler leaves without a profile.
        self.stop = threading.Event()
        self.sampler = ThreadPoolExecutor(1, thread_name_prefix="mag-cpu-profile")

    async def run(self, app, kind: str, requested: str | None) -> Path:
        if kind in self.running:
            raise HTTPException(409, RUNNING)
        admit(app)
        self.running.add(kind)
        try:
            now = clock
            extension, _ = KINDS[kind]
            name = f"{kind}-{os.getpid()}-{int(now())}.{extension}"
            if kind == "cpu":
                stop = self.stop
                return await asyncio.get_running_loop().run_in_executor(
                    self.sampler, written, requested, name, lambda: cpu.capture(stop)
                )
            return await asyncio.to_thread(
                written, requested, name, lambda: heap.capture(now)
            )
        finally:
            self.running.discard(kind)

    async def asked(self, app, kind: str) -> None:
        """A capture a signal asked for: it ends in a record, never in an error."""
        try:
            path = await self.run(app, kind, None)
        except HTTPException as exc:
            _LOG.warning("diagnostic %s capture: %s", kind, exc.detail)
        except Exception as exc:
            _LOG.warning("diagnostic %s capture failed: %s", kind, type(exc).__name__)
        else:
            # The name alone: the folders above it name the user.
            _LOG.info("diagnostic %s capture written: %s", kind, path.name)


@contextlib.asynccontextmanager
async def listening(app):
    """SIGPROF and SIGUSR1 while the server runs."""
    captures: Captures = app.state.mag_diagnostics
    captures.stop = threading.Event()
    async with signals.installed(partial(captures.asked, app)):
        try:
            yield
        finally:
            captures.stop.set()


def register(app, token: str) -> None:
    from multiagentg.infrastructure.agent_server.agent_server import (
        _check_bearer_or_401,
    )

    captures = app.state.__dict__["mag_diagnostics"] = Captures()

    def guarded(handler):
        # Returned, not raised: the mounted server's own handler rewrites a 5xx
        # exception, and these errors are exactly `{detail}`.
        @functools.wraps(handler)
        async def wrapper(request: Request):
            try:
                return await handler(request)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, exc.status_code)

        return wrapper

    async def answer(request: Request, kind: str):
        _check_bearer_or_401(request, token)
        if await request.body():
            raise HTTPException(400, "the request takes no body")
        path = await captures.run(
            request.app, kind, request.query_params.get("directory")
        )
        return {
            "path": str(path),
            "format": KINDS[kind][1],
            "pid": os.getpid(),
            "size_bytes": path.stat().st_size,
        }

    @app.get("/api/diagnostico")
    @guarded
    async def diagnostico(request: Request):
        _check_bearer_or_401(request, token)
        admit(request.app, export=True)
        name = f"mag-diagnostico-{int(clock())}.zip"
        path = await asyncio.to_thread(
            written, None, name, lambda: bitacora.paquete(mag_api._base())
        )
        return FileResponse(path, media_type="application/zip", filename=name)

    @app.post("/api/debug/heap-dump")
    @guarded
    async def heap_dump(request: Request):
        return await answer(request, "heap")

    @app.post("/api/debug/cpu-profile")
    @guarded
    async def cpu_profile(request: Request):
        return await answer(request, "cpu")
