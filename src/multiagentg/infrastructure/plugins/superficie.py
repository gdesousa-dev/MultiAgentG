"""The routes of the plugins, over the manifest the state directory already has (P-122).

`GET /api/plugins` answers what the manifest declares, what the discovery finds
and what the gate did with it: the plugins with their admitted hooks —each with the point of the
turn, the declared mode and the effect it would have under
`application.hooks.sentido_de_hook`— and the refusals with their reasons.

The read is the long-lived one, so it is the one that keeps a registry
(`recarga`, K-7): a plugin whose declaration changed on disk is followed on the
next read of this route, without a restart, and what the route answers is what
the manifest and the gate say NOW. Nothing else changes: the same manifest
reader, the same gate, the same loader, and a notice —never a refusal— when a
plugin that broke on disk keeps running with the last declaration that worked.

What no route does here is run a hook or load anything: the one that runs a
plugin's hook is `puerta.ejecutar_hook`, in process, behind the gate. A route
that ran one would be a second, ungated way to reach whatever the hook's command
does, which is exactly what this product does not have. Reading, on the other
hand, is inert data: it says what is declared, nothing else.

Layer: infrastructure. It mounts over the vendored server and imports the
vendor only where the routes need its auth helper.

**Hook point.** The mount calls this from
`infrastructure/agent_server/agent_server.py`, in `_registrar_rutas_propias`,
next to the registration of P-113's export/import and P-127's references, and
it does not hang by itself: `tests/multiagentg/test_vendor_plugins.py` walks
that cable on the app the product mounts, so a deleted call is not silent.
"""

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from multiagentg.infrastructure.managed_config import ManagedConfigError
from multiagentg.infrastructure.plugins.descubrimiento import legible
from multiagentg.infrastructure.plugins.manifiesto import PluginDeclarado
from multiagentg.infrastructure.plugins.recarga import registro_del_proceso
from multiagentg.infrastructure.plugins.registro import (
    MANIFIESTO,
    Cargado,
    Resultado,
    cargar_declarados,
)
from multiagentg.infrastructure.plugins.selection import (
    PluginSupervisor,
    Reconciliador,
    RuntimePlan,
    SelectionDecision,
    campos,
)

#: One read at a time: the registry of the process is not shared between threads.
_LECTURA = threading.Lock()


class ConEspacio(Protocol):
    """What the route needs of the live session: the workspace in use, or None."""

    def espacio(self) -> str | None: ...


def _decision(decision) -> dict:
    return {
        "punto": decision.punto,
        "veredicto": decision.veredicto.value,
        "motivo": legible(decision.motivo),
        "efecto": decision.sentido.efecto.value if decision.sentido else None,
    }


def _nombre(cargado: Cargado) -> str:
    """The name the answer gives: a discovered plugin is called as its folder.

    Its manifest is a repository's text and could say the name of another
    plugin. A declared one keeps the name its manifest says.
    """
    if cargado.origin == MANIFIESTO:
        return legible(cargado.cargado.name)
    return cargado.declaracion.name


def _seleccion(decision: SelectionDecision, declaracion: PluginDeclarado) -> dict:
    return campos(decision, declaracion.options, declaracion.runtime)


def _plugins(resultado: Resultado) -> list[dict]:
    """The loaded and the disabled ones, in the order of the inventory."""
    cargados = {c.declaracion.name: c for c in resultado.cargados}
    salida: list[dict] = []
    for candidato in resultado.candidatos:
        declaracion = candidato.declaracion
        if candidato.ruta is None:
            continue
        decision = resultado.seleccion[declaracion.name]
        cargado = cargados.get(declaracion.name)
        if not decision.enabled:
            nombre, version, decisiones = declaracion.name, "", []
        elif cargado is not None:
            nombre, version = _nombre(cargado), legible(cargado.cargado.version)
            decisiones = [_decision(d) for d in cargado.decisiones]
        else:
            continue
        salida.append(
            {
                "name": nombre,
                "version": version,
                "source": legible(declaracion.source),
                "hooks": decisiones,
                "origin": candidato.origin,
                **_seleccion(decision, declaracion),
            }
        )
    return salida


def _planes(resultado: Resultado) -> tuple[RuntimePlan, ...]:
    """The admitted declarations that grant a runtime, in inventory order."""
    rutas = {
        c.declaracion.name: c.ruta for c in resultado.candidatos if c.ruta is not None
    }
    return tuple(
        RuntimePlan(
            c.declaracion.name,
            rutas[c.declaracion.name].resolve(),
            c.declaracion.options,
            c.declaracion.runtime,
        )
        for c in resultado.cargados
        if c.declaracion.runtime is not None
    )


def estado_de_plugins(cwd: Path | str | None = None) -> dict:
    """The plugin system as it is right now: found, admitted and refused.

    `cwd` is the project whose `.opencode/plugins/` is discovered as well; with
    none, only the plugins folder is. Each plugin says its `origin`.

    With the switch off (`MAG_PLUGINS=0`) the answer says only that: nothing was
    read, so nothing was loaded. With the vendored tree not materialized the
    reason of every refusal says it, which is the answer the product gives when
    its loader is missing.

    The read carries the registry of this process, so the answer follows the
    disk: a plugin that changed is the one that answers, not the one the server
    booted with. `avisos` says the same about a plugin that could not be read
    again and is still running with its last good declaration.

    No control character of a plugin's files travels: an interface that prints
    the answer as it is does not have to clean it.
    """
    return _leer(cwd)[0]


def _leer(cwd: Path | str | None) -> tuple[dict, tuple[RuntimePlan, ...]]:
    """The answer of the route, and what it asks a supervisor to be running."""
    with _LECTURA:
        resultado = cargar_declarados(registro=registro_del_proceso(), cwd=cwd)
    if not resultado.encendido:
        return {"on": False}, ()
    plugins = _plugins(resultado)
    estado = {
        "on": True,
        "plugins": plugins,
        "rechazados": [
            {"name": nombre, "motivo": legible(motivo)}
            for nombre, motivo in resultado.rechazados
        ],
        "avisos": [
            {"name": nombre, "motivo": legible(motivo)}
            for nombre, motivo in resultado.avisos
        ],
    }
    return estado, _planes(resultado)


def registrar_rutas(
    app,
    token: str,
    autenticar: Callable[..., None],
    sesion: ConEspacio | None = None,
    supervisor: PluginSupervisor | None = None,
) -> None:
    """`GET /api/plugins`, the plugins and what the gate decided (P-122).

    `sesion` is the live session of the server, and the only place the project
    comes from: a caller cannot name a folder to look at. With no session, or
    with no workspace in it, no project is discovered. The disk is read in a
    worker thread, so a slow folder does not stop the rest of the server.

    `autenticar` is the credential check of the product —`autenticar_peticion`
    of `agent_server.gate_ejecucion`, the one the conversation surface uses
    (the session key or our Bearer, plus loopback), called as
    `autenticar(request, token)` and refusing by raising— given by the mount:
    this package hangs from `agent_server`, so importing it back would close a
    cycle between components (R5 of `mag capas`). The route is registered after
    our own routes, so the middleware that checks Bearer before the body does
    not reject the session key.

    It takes no `conversations_path`: the plugins live in the state directory,
    the one `MULTIAGENTG_HOME` names, and not next to the conversations. The
    route is read-only —the hook of a plugin runs in process, behind the gate—,
    so with a server that does not know where its conversations live there is
    nothing here that stops working either.
    """
    from fastapi import HTTPException, Request
    from fastapi.concurrency import run_in_threadpool

    reconciliador = Reconciliador(supervisor)
    # The mount's lifespan awaits it; an app with the default one runs the event.
    app.state.cerrar_plugins = reconciliador.cerrar

    async def al_apagar() -> None:
        await app.state.cerrar_plugins()

    app.router.add_event_handler("shutdown", al_apagar)

    @app.get("/api/plugins")
    async def get_plugins(request: Request):
        autenticar(request, token)
        try:
            cwd = sesion.espacio() if sesion is not None else None
            async with reconciliador.turno:
                try:
                    estado, planes = await run_in_threadpool(_leer, cwd)
                except ManagedConfigError:
                    await reconciliador.reconciliar(())
                    raise
                for nombre, motivo in await reconciliador.reconciliar(planes):
                    estado.setdefault("avisos", []).append(
                        {"name": legible(nombre), "motivo": motivo}
                    )
            return estado
        except ValueError as e:
            raise HTTPException(status_code=500, detail=str(e)) from e
