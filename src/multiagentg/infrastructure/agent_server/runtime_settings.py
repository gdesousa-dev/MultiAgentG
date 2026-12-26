"""The runtime settings: where they are read and where they are applied.

The five knobs of `domain.settings` are sections of the product's own
configuration: `prefs.toml` of the state folder and the project's
`.mag/prefs.toml` layer (P-120), read with `mag_api.leer_prefs`, the same reader
the gate and the caps of `media.image` use. There is no second file, no second
reader and no environment variable: a knob keeps one meaning in the two layers
and one validation serves both.

Two of them change how the vendored agent behaves, and both are applied on the
points the vendored tree already exposes, without editing a vendored file:

- the `shell` and the idle unload hang on `resolve_tool`, the single point
  where the agent turns each tool of its list into a tool with an executor
  (`herramientas` installs its own hook there for the same reason);
- the caps of `tool_output` hang on the same point, installed outermost so the
  cap reads the observation the other hooks already produced.

Everything is read per call, with the working directory of the conversation
when there is one, so a setting changed while the server lived applies to the
next decision —the same freshness the gate has for every other knob. A
hand-edited file with a value that is not the one its section declares leaves
the documented defaults in force and says so in the log, because a value that
cannot be read is not a reason to stop working.
"""

import functools
import logging
import threading
import time

from multiagentg.domain.settings import (
    IdleUnload,
    OutputCaps,
    SettingsError,
    TerminalSetting,
    UpdatePolicy,
    WatcherSetting,
)

_REGISTRO = logging.getLogger("multiagentg.agent_server")

#: The mark that says a `resolve_tool` is already ours.
_MARCA = "_mag_ajustes_del_runtime"


# --- Reading ----------------------------------------------------------------


def _leer(cwd: str | None, seccion: str, modelo):
    """One section of the configuration as its model, with the defaults.

    The reading is `leer_prefs`'s, so the project layer and the validation are
    the ones every other knob already has. Only the shape of a hand-edited file
    is caught here: writing goes through `mag_api`'s validation, so this is the
    read side of a rule the product already has.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    bloque = mag_api.leer_prefs(cwd).get(seccion, {})
    try:
        return modelo.from_dict(bloque)
    except SettingsError as exc:
        _REGISTRO.warning(
            "%s invalid (%s): defaults and system values in force", seccion, exc
        )
        return mag_api.de_reserva(seccion, modelo.from_dict, SettingsError)


def leer_shell(cwd: str | None = None) -> TerminalSetting:
    """The shell the agent's terminal runs, for a working directory."""
    return _leer(cwd, "terminal", TerminalSetting)


def leer_politica_update(cwd: str | None = None) -> UpdatePolicy:
    """Whether the update check may run, for a working directory."""
    return _leer(cwd, "updates", UpdatePolicy)


def leer_ignore_del_observador(cwd: str | None = None) -> WatcherSetting:
    """The globs a file walker skips, for a working directory."""
    return _leer(cwd, "watcher", WatcherSetting)


def leer_topes_de_salida(cwd: str | None = None) -> OutputCaps:
    """The caps a tool's output must respect, for a working directory."""
    return _leer(cwd, "tool_output", OutputCaps)


def leer_descarga_inactiva(cwd: str | None = None) -> IdleUnload:
    """How long an idle shell stays loaded, for a working directory."""
    return _leer(cwd, "idle", IdleUnload)


def cwd_de_estado(estado) -> str:
    """The working directory a conversation state declares, or "".

    It is the same value the caps of `media.image` and the execution gate read:
    where the conversation is, which is where the project's layer lives.
    """
    espacio = getattr(estado, "workspace", None)
    return str(getattr(espacio, "working_dir", "") or "")


# --- The caps of tool output ------------------------------------------------


def instalar_topes_de_salida() -> None:
    """Cap the text a tool leaves the model with, when a cap is configured.

    The hook is `resolve_tool`, the same one the caps of `media.image` and the
    tolerance of unregistered tools use, and it is installed outermost: the cap
    reads the observation those two already produced, so it bounds what is
    finally sent and not an intermediate form of it.

    Nothing is installed while no cap is configured. A wrapper around a tool's
    executor is invisible to an `isinstance` check the tool makes on its own
    executor —the vendored `glob` tool asks whether its executor is parallel
    safe that way—, so an idle knob must not cost anyone the parallelism the
    tool declared. With a cap set, that cost is accepted and documented.
    """
    from openhands.sdk.agent import base

    if getattr(base.resolve_tool, _MARCA, False):
        return
    if not leer_topes_de_salida().capped:
        _REGISTRO.info(
            "tool_output has no cap (max_lines and max_bytes both 0): nothing installed"
        )
        return
    base.resolve_tool = _con_topes(base.resolve_tool)


def _con_topes(original):
    @functools.wraps(original)
    def resolve_tool(tool_spec, conv_state):
        herramientas = original(tool_spec, conv_state)
        cwd = cwd_de_estado(conv_state)
        return [_con_tope(herramienta, cwd) for herramienta in herramientas]

    setattr(resolve_tool, _MARCA, True)
    return resolve_tool


def _con_tope(herramienta, cwd: str):
    """The same tool, with the text of its observation capped.

    A tool with no executor (a client tool, a registration placeholder) comes
    back as it arrived: it has no observation to cap and setting None here
    would only break it later.
    """
    ejecutor = getattr(herramienta, "executor", None)
    if ejecutor is None:
        return herramienta
    return herramienta.set_executor(_EjecutorConTope(ejecutor, cwd))


class _EjecutorConTope:
    """One tool executor, capped at the working directory of its conversation.

    The caps are read per call, with the conversation's working directory when
    the agent passes one, so a cap changed while the conversation lived applies
    to the next call. `close` is delegated and not invented, and any other
    attribute falls through to the wrapped executor, so a tool that asks its
    executor something keeps its answer.
    """

    def __init__(self, original, cwd: str) -> None:
        self._original = original
        self._cwd = cwd

    def __call__(self, action, conversation=None):
        observacion = self._original(action, conversation)
        espacio = self._cwd
        if conversation is not None:
            viva = cwd_de_estado(getattr(conversation, "state", None))
            if viva:
                espacio = viva
        return acotar_observacion(observacion, leer_topes_de_salida(espacio))

    def close(self) -> None:
        cerrar = getattr(self._original, "close", None)
        if callable(cerrar):
            cerrar()

    def __getattr__(self, nombre: str):
        if nombre.startswith("_"):
            raise AttributeError(nombre)
        return getattr(self._original, nombre)


def acotar_observacion(observacion, topes: OutputCaps):
    """The observation, with the text it carries inside the caps.

    The text of an observation is where every observation's text for the model
    comes from (`Observation.text` concatenates it), so capping it bounds what
    is sent even for a tool that renders its own fields afterwards. What a tool
    appends after that text —an exit code, a working directory, a Python
    interpreter— is metadata and is not counted.

    The note that says the answer was cut is written at the end of the text
    that was cut, so no object of the vendored tree is built here and the cap
    works with the observation as it arrived. Images are not text and travel
    untouched: a cap on lines and bytes says nothing about pixels, and the caps
    of `media.image` govern those.
    """
    if not topes.capped:
        return observacion
    contenido = list(getattr(observacion, "content", None) or [])
    if not contenido:
        return observacion
    nueva: list = []
    cortado = False
    ultimo_texto = -1
    for item in contenido:
        texto = getattr(item, "text", None)
        if texto is None:
            nueva.append(item)
            continue
        limitado = topes.truncate(texto)
        if limitado == texto:
            nueva.append(item)
            continue
        cortado = True
        ultimo_texto = len(nueva)
        nueva.append(item.model_copy(update={"text": limitado}))
    if not cortado:
        return observacion
    con_aviso = nueva[ultimo_texto].model_copy(
        update={"text": f"{nueva[ultimo_texto].text}\n{_aviso_de_tope(topes)}"}
    )
    nueva[ultimo_texto] = con_aviso
    return observacion.model_copy(update={"content": nueva})


def _aviso_de_tope(topes: OutputCaps) -> str:
    return (
        "[output capped at "
        f"{topes.max_lines or '?'} lines / {topes.max_bytes or '?'} bytes: "
        "the cap is tool_output in prefs.toml]"
    )


# --- The idle unload of a shell --------------------------------------------


class DescargaInactiva:
    """A tool executor that closes what it holds after a long silence.

    A conversation's terminal keeps a shell process for as long as the
    conversation lives. With `idle.unload_after` set, a shell that has not run
    anything for that long is closed before the next command, and the next
    command finds a fresh one: the vendored executor rebuilds a closed session
    on its own, so nothing here restarts anything.

    With the knob at zero —the product's behavior today— nothing is ever
    closed here. The decision is taken per call, under a lock, so two commands
    arriving together cannot both close and both restart.
    """

    def __init__(self, original, cwd: str, reloj=time.monotonic) -> None:
        self._original = original
        self._cwd = cwd
        self._reloj = reloj
        self._ultimo = reloj()
        self._cerrojo = threading.Lock()

    def __call__(self, action, conversation=None):
        with self._cerrojo:
            ahora = self._reloj()
            espacio = self._cwd
            if conversation is not None:
                viva = cwd_de_estado(getattr(conversation, "state", None))
                if viva:
                    espacio = viva
            ajuste = leer_descarga_inactiva(espacio)
            if ajuste.due(self._ultimo, ahora):
                self._descargar()
            self._ultimo = self._reloj()
        return self._original(action, conversation)

    def _descargar(self) -> None:
        cerrar = getattr(self._original, "close", None)
        if not callable(cerrar):
            return
        try:
            cerrar()
        except Exception as exc:  # a shell that will not close is only a leak
            _REGISTRO.warning("the idle terminal could not be unloaded: %s", exc)

    def close(self) -> None:
        cerrar = getattr(self._original, "close", None)
        if callable(cerrar):
            cerrar()

    def __getattr__(self, nombre: str):
        if nombre.startswith("_"):
            raise AttributeError(nombre)
        return getattr(self._original, nombre)
