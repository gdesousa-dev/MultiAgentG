"""Diagnostics after an agent edit, reusing the project's own checkers.

Parity row 38: after an edit only the formatter ran, so the agent learned
about a type or lint error only when it thought of running the checker.
Here the checkers that ship with the product (`ruff check`, and `ty` when
installed) run over exactly the files the edit touched, and what they
find is appended to the observation the agent receives, so the agent sees
the error right after causing it.

Same seams and governance as `formato_tras_escritura` (P-116): the real
hook point is `Agent._execute_action_event`, the post_tool sense decides
(only `allow` diagnoses), only the paths the action wrote are checked,
and the plan folder is excluded —a checker there would run what `plan`
wrote. A checker that cannot run is a skip, never a break of the loop.
"""

import logging
from collections.abc import Iterator
from pathlib import Path

from multiagentg.infrastructure import formato
from multiagentg.infrastructure.agent_server.formato_tras_escritura import (
    _in_the_plan_folder,
)

logger = logging.getLogger(__name__)

_MARCA = "_mag_diagnostico_tras_escritura"

#: One checker output is capped so an observation cannot become a dump.
MAX_LINEAS = 5
#: Seconds a checker may take before it is abandoned.
TIMEOUT_S = 60


def _diagnostico_de(ruta: Path) -> str | None:
    """What the project's checkers say about `ruta`, or None if all clean.

    `ruff check` runs when installed; `ty check` when installed. Both only
    on Python files: they are the checkers this product ships and runs on
    itself. A tool that is missing is skipped, and a tool that fails to
    run is logged, never raised.
    """
    if ruta.suffix != ".py":
        return None
    avisos: list[str] = []
    for nombre, argumentos in (("ruff", ["check"]), ("ty", ["check"])):
        binario = formato._binario(nombre)
        if binario is None:
            continue
        try:
            resultado = _correr(binario, [*argumentos, str(ruta)])
        except Exception as exc:
            logger.warning("diagnóstico %s de %s no corrió: %s", nombre, ruta, exc)
            continue
        if resultado is None or not resultado.strip():
            continue
        lineas = resultado.strip().splitlines()[:MAX_LINEAS]
        avisos.append(f"{nombre}: " + " | ".join(lineas))
    return "\n".join(avisos) or None


def _correr(binario: str, argumentos: list[str]) -> str | None:
    import subprocess

    corrido = subprocess.run(
        [binario, *argumentos],
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_S,
    )
    if corrido.returncode == 0:
        return None
    return (corrido.stdout or "") + (corrido.stderr or "")


def _ficheros_diagnosticables(action_event, carpeta: str | None) -> Iterator[Path]:
    """The Python files this action wrote, inside the conversation folder."""
    if not carpeta:
        return
    raiz = Path(carpeta).resolve()
    from multiagentg.infrastructure.agent_server.gate_ejecucion import rutas_editadas

    for ruta in rutas_editadas(action_event):
        try:
            fichero = (raiz / ruta).resolve()
        except OSError, ValueError:
            continue
        if (
            fichero.is_relative_to(raiz)
            and fichero.is_file()
            and not _in_the_plan_folder(str(fichero))
        ):
            yield fichero


def _avisos(action_event, carpeta: str | None) -> str:
    """The diagnostics of everything this action wrote, joined, or ""."""
    trozos = []
    for fichero in _ficheros_diagnosticables(action_event, carpeta):
        try:
            aviso = _diagnostico_de(fichero)
        except Exception:
            logger.exception("no se pudo diagnosticar %s", fichero)
            continue
        if aviso:
            trozos.append(f"{fichero.name}: {aviso}")
    return "\n".join(trozos)


def _anexar(eventos, aviso: str) -> None:
    """Append the diagnostics to every observation that carries text.

    The vendor's events are not imported here: the ones that hold an
    `observation.text` receive it, whatever their class, and the ones that
    do not are left alone.
    """
    if not aviso:
        return
    for evento in eventos if isinstance(eventos, (list, tuple)) else ():
        observacion = getattr(evento, "observation", None)
        if observacion is None:
            continue
        texto = (
            observacion.text
            if isinstance(getattr(observacion, "text", None), str)
            else None
        )
        if texto is not None:
            try:
                observacion.text = texto + "\n" + aviso
            except Exception:
                logger.warning("diagnóstico no se pudo anexar a la observación")


def _envolver_ejecucion(clase) -> None:
    """`_execute_action_event` diagnoses what it wrote (idempotente)."""
    original = clase._execute_action_event
    if getattr(original, _MARCA, False):
        return

    import functools

    from multiagentg.application.hooks import Efecto, sentido_de_hook
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        _directorio_de_trabajo,
        modo_de_hook,
    )

    @functools.wraps(original)
    def _execute_action_event(self, conversation, action_event):
        eventos = original(self, conversation, action_event)
        sentido = sentido_de_hook("post_tool", modo_de_hook("post_tool"))
        if sentido.efecto is Efecto.PERMITIR:
            carpeta = _directorio_de_trabajo(getattr(conversation, "state", None))
            try:
                _anexar(eventos, _avisos(action_event, carpeta))
            except Exception:
                logger.exception("diagnóstico tras escritura falló")
        return eventos

    setattr(_execute_action_event, _MARCA, True)
    clase._execute_action_event = _execute_action_event


def instalar_diagnostico_tras_escritura() -> None:
    """Engancha el diagnóstico tras la escritura (idempotente)."""
    from openhands.sdk.agent import Agent

    _envolver_ejecucion(Agent)
