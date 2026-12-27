"""The four parameters of the shell tool: work directory, millisecond timeout,
background execution and output to a managed file (B-27).

Layer: infrastructure, with the mounting of the vendored agent server. The
vendor is imported lazily, so the module loads without it.

What each parameter is and where it is decided:

- `work_dir` decides the gate, not this module. The decision is
  `application.command_gate.decidir_shell`, which judges the command with that
  directory as its `cwd` (what a relative path names depends on where it runs)
  AND the directory itself as a path, with the `read` rules and the protected
  paths that already govern any other path outside the working directory. The
  strictest of the two wins. It is decided again in front of the executor
  because `gate_ejecucion` reads the command and the workspace directory of the
  conversation, never a parameter of the action, so a directory outside the
  workspace would otherwise run against a decision taken elsewhere. A command
  the gate refuses never starts: the refusal is an error observation carrying
  the reason, the same shape the vendored session uses for its own rejections.
- `background` decides nothing of its own: the same command is judged by the
  same rules, and the vendored bash route it runs on goes through the same
  execution gate (`BashEventService.start_bash_command`, wrapped by the
  product). A long command stops holding the turn and, when it ends, an
  environment message says so, with the exit code and the file its output went
  to — the same channel the vendored conversation already uses for the feedback
  it injects mid-turn.
- `timeout_ms` is the vendored timeout in milliseconds: the vendored field is
  seconds (a float), so the conversion is exact and there is no second timeout.
- `output_file` names a file inside the directory the vendored terminal already
  writes its full output to (`env_observation_persistence_dir`), with the same
  cap the vendored truncation applies. No secret reaches it: the text is masked
  with the conversation's own secret registry, the same masking the vendored
  executor applies to its observation, and without a registry to mask with the
  file is simply not written.

The parameters travel on the same tool the agent already has. Nothing is
registered a second time and no executor is written: `resolve_tool` —the point
by which the agent turns each tool of its list into the vendored one— is
wrapped so the terminal carries the wider schema and its executor is wrapped so
the parameters are honoured. Everything the vendored session and the vendored
bash route already do, they keep doing: this module only decides, translates and
reports.
"""

import asyncio
import functools
import importlib
import logging
import re
import threading
from pathlib import Path
from platform import system as _sistema
from uuid import uuid4

from multiagentg.application.command_gate import (
    TOPE_DE_TIMEOUT_MS,
    Accion,
    ParametrosDeShell,
    decidir_shell,
    directorio_de_trabajo,
)

_MARCA = "_mag_parametros_de_shell"
_REGISTRO = logging.getLogger("multiagentg.agent_server")

#: The tool whose four parameters these are.
_TERMINAL = "terminal"
#: The cap of a managed output file. The repo's own cap for everything it
#: writes on disk (5 MiB, as in the media caps and the log rotation).
_TOPE_DE_SALIDA = 5 * 1024 * 1024
#: A file name: one component, no traversal, no separators.
_NOMBRE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,63}$")
#: The shells whose runspace a `Push-Location` changes.
_SHELLS_DE_POWERSHELL = frozenset({"pwsh", "powershell"})
#: How the seconds of the vendored bash route are asked for when the request
#: came in milliseconds.
_SEGUNDOS_MINIMOS = 1


def _definicion():
    """The vendored terminal module, entered lazily.

    `importlib` and not a `from`: the vendor is not a dependency of the lock —
    it is the tree under `vendor/`, which the static analyser is told to exclude—
    and this module must load without it, as the rest of the mounting does.
    """

    return importlib.import_module("openhands.tools.terminal.definition")


def _peticion_de_bash():
    """The vendored request of the bash route, entered lazily as above."""

    return importlib.import_module("openhands.agent_server.models").ExecuteBashRequest


def _mensaje_de_entorno():
    """The vendored message event of an environment note, lazily."""

    return importlib.import_module(
        "openhands.sdk.event.llm_convertible.message"
    ).MessageEvent


def instalar_parametros_de_shell() -> None:
    """Give the terminal tool the four parameters, idempotently.

    It goes on `resolve_tool` of the vendored agent, the same hook the product
    already installs for the tool tolerance and for the media caps, so the
    mounting decides the order in one place and neither hook changes what the
    other one sees. The action is built HERE, at mounting time, and not at the
    first command: a conversation is stored with the name of its action type, and
    one restored has to find that name in the registry before it resolves any
    tool.
    """

    from openhands.sdk.agent import base

    if getattr(base.resolve_tool, _MARCA, False):
        return
    _accion_extendida()
    base.resolve_tool = _con_parametros(base.resolve_tool)


def _con_parametros(original):
    @functools.wraps(original)
    def resolve_tool(tool_spec, conv_state):
        herramientas = original(tool_spec, conv_state)
        return [_extender(herramienta, conv_state) for herramienta in herramientas]

    setattr(resolve_tool, _MARCA, True)
    return resolve_tool


def _extender(herramienta, conv_state):
    """The terminal tool, with the four parameters and its executor wrapped.

    A tool with no executor —a client tool, a registration placeholder— comes
    back as it arrived: there is nothing to wrap and setting None here would
    only break it later.
    """

    if getattr(herramienta, "name", "") != _TERMINAL:
        return herramienta
    ejecutor = getattr(herramienta, "executor", None)
    if ejecutor is None:
        return herramienta
    return herramienta.model_copy(
        update={
            "action_type": _accion_extendida(),
            "executor": EjecutorDeParametros(ejecutor, conv_state),
        }
    )


_ACCION: type | None = None


def _accion_extendida() -> type:
    """The terminal action with the four parameters declared (built once).

    The vendored action is the base, so every field it already validates keeps
    validating, and the four new ones reach the schema the model reads and the
    validation `Tool.__call__` does before executing.
    """

    global _ACCION
    if _ACCION is not None:
        return _ACCION
    from pydantic import Field

    TerminalAction = _definicion().TerminalAction

    # It is built with `type()` and not with a `class` statement because the
    # vendor is not a dependency of the lock: the class has to be made when the
    # vendor is entered, and a class written inside a function carries
    # `<locals>` in its `__qualname__`, which pydantic refuses to serialise (the
    # tool definition is serialised every time a conversation is answered).
    _ACCION = type(
        "AccionDeTerminal",
        (TerminalAction,),
        {
            "__module__": __name__,
            "__qualname__": "AccionDeTerminal",
            "__doc__": "The terminal action with the four parameters of B-27.",
            "__annotations__": {
                "work_dir": str | None,
                "timeout_ms": int | None,
                "background": bool,
                "output_file": str | None,
            },
            "work_dir": Field(
                default=None,
                description=(
                    "Optional. The directory the command runs in, absolute or "
                    "relative to the conversation's working directory. Whatever is "
                    "outside the working directory follows the permission rules that "
                    "already govern any other path. A directory that only settles "
                    "when the shell expands it is refused."
                ),
            ),
            "timeout_ms": Field(
                default=None,
                ge=1,
                le=TOPE_DE_TIMEOUT_MS,
                description=(
                    "Optional. The maximum time of the command, in MILLISECONDS "
                    f"(1 to {TOPE_DE_TIMEOUT_MS}). The plain `timeout` field is in "
                    "seconds; this one exists so a short cut is not rounded away."
                ),
            ),
            "background": Field(
                default=False,
                description=(
                    "Optional. If true the command does not hold the turn: it starts "
                    "now and, when it finishes, a message in the conversation says "
                    "so with its exit code and the file its output went to. The "
                    "permission rules decide it exactly as a command that holds the "
                    "turn."
                ),
            ),
            "output_file": Field(
                default=None,
                description=(
                    "Optional. Name of the file the complete output goes to, inside "
                    "the directory the terminal already writes its full output to. "
                    "It is a single name: no separators and no traversal."
                ),
            ),
        },
    )
    return _ACCION


def _parametros(action) -> ParametrosDeShell:
    return ParametrosDeShell(
        work_dir=getattr(action, "work_dir", None),
        timeout_ms=getattr(action, "timeout_ms", None),
        background=bool(getattr(action, "background", False)),
        output_file=getattr(action, "output_file", None),
    )


def _contexto(cwd: str | None):
    """The configuration the gate decides with, read as the gate reads it."""

    from multiagentg.infrastructure.agent_server.gate_ejecucion import current_context

    return current_context(cwd)


def _directorio(conversation, conv_state) -> str | None:
    """The working directory of the conversation: the live one, then the stored."""

    for portador in (conversation, conv_state):
        estado = getattr(portador, "state", portador)
        espacio = getattr(estado, "workspace", None)
        ruta = getattr(espacio, "working_dir", None)
        if ruta:
            return str(ruta)
    return None


def _es_powershell(ejecutor) -> bool:
    """True if the runspace of the session is a PowerShell one.

    The shell the vendored session was built with decides it: on Windows the
    mounting fixes `pwsh`, and without a declared shell the vendored factory
    picks the one of the platform.
    """

    shell = getattr(ejecutor, "shell_path", None)
    if isinstance(shell, str) and shell.strip():
        return Path(shell).name.lower().removesuffix(".exe") in _SHELLS_DE_POWERSHELL
    return _sistema() == "Windows"


def _con_directorio(comando: str, directorio: str, powershell: bool) -> str:
    """The command as it has to be written to run in `directorio`.

    On a POSIX shell a subshell holds the change: the session stays where it
    was. On PowerShell there is no subshell that keeps both things —a script
    block changes the runspace's location and a `Pop-Location` reports the exit
    code of that pop instead of the one of the command—, so the location changes
    and stays: the observation says which directory it ended in, which is the
    one thing the agent can see.
    """

    if powershell:
        return f"Set-Location -LiteralPath {_entre_comillas(directorio, powershell)}; {comando}"
    return f"(cd {_entre_comillas(directorio, powershell)} && {comando})"


def _entre_comillas(texto: str, powershell: bool) -> str:
    if powershell:
        return "'" + texto.replace("'", "''") + "'"
    return "'" + texto.replace("'", "'\\''") + "'"


def _segundos(timeout_ms: int | None) -> float | None:
    return None if timeout_ms is None else timeout_ms / 1000


def _segundos_enteros(timeout_ms: int | None) -> int:
    """The milliseconds as the vendored bash route wants them: whole seconds."""

    if timeout_ms is None:
        return _SEGUNDOS_MINIMOS
    return max(_SEGUNDOS_MINIMOS, round(timeout_ms / 1000))


def _rechazo(comando: str, motivo: str):
    TerminalObservation = _definicion().TerminalObservation
    return TerminalObservation.from_text(
        text=f"[B-27] no se ejecuta: {motivo}",
        command=comando,
        is_error=True,
    )


class _Trabajos:
    """The background jobs of this process, with their state.

    It is memory, not a store: a job that outlives the process leaves its output
    in the managed file and the notification already went out. The lock is what
    makes the registration readable from another thread.
    """

    def __init__(self) -> None:
        self._cerrojo = threading.Lock()
        self._trabajos: dict[str, dict] = {}

    def anotar(self, comando: str) -> str:
        clave = uuid4().hex[:12]
        with self._cerrojo:
            self._trabajos[clave] = {
                "comando": comando,
                "estado": "en curso",
                "codigo": None,
            }
        return clave

    def marcar(self, clave: str, estado: str, codigo: int | None = None) -> None:
        with self._cerrojo:
            trabajo = self._trabajos.get(clave)
            if trabajo is not None:
                trabajo["estado"] = estado
                trabajo["codigo"] = codigo

    def listar(self) -> dict[str, dict]:
        with self._cerrojo:
            return {clave: dict(t) for clave, t in self._trabajos.items()}


_TRABAJOS = _Trabajos()


def trabajos() -> dict[str, dict]:
    """The background jobs of this process, as a plain copy."""

    return _TRABAJOS.listar()


class EjecutorDeParametros:
    """The terminal executor, with the four parameters decided and translated.

    The vendored executor does the running; this one decides what may run and
    hands it the command the shell has to see, with the timeout already in the
    unit the vendored field takes and, for a background job, without waiting for
    it. `close` is delegated and not invented: the vendored conversation closes
    the executor of every tool on shutdown. So is `interrupt`, which is how
    stopping a conversation reaches the command that is running.
    """

    def __init__(self, original, conv_state) -> None:
        self._original = original
        self._conv_state = conv_state

    def __call__(self, action, conversation=None):
        parametros = _parametros(action)
        comando = getattr(action, "command", "") or ""
        cwd = _directorio(conversation, self._conv_state)
        contexto = _contexto(cwd)
        decision = decidir_shell(comando, parametros, contexto, cwd)
        if decision.accion is not Accion.PERMITIR:
            # A tool cannot ask for a confirmation: what the gate would ask
            # about is refused with its reason, and nothing runs.
            _REGISTRO.warning(
                "los parámetros del shell se niegan (%s): %s", comando, decision.motivo
            )
            return _rechazo(comando, decision.motivo)
        if parametros.background:
            return self._en_segundo_plano(
                comando,
                parametros,
                cwd,
                _directorio_pedido(parametros, contexto, cwd),
                conversation,
            )
        _cerrar_si_la_shell_acabo(self._original)
        return self._original(
            _traducida(
                action,
                comando,
                _directorio_pedido(parametros, contexto, cwd),
                parametros,
                self._original,
            ),
            conversation,
        )

    def _en_segundo_plano(self, comando, parametros, cwd, directorio, conversation):
        clave = _TRABAJOS.anotar(comando)
        try:
            ruta = _ruta_gestionada(parametros, conversation, clave)
        except ValueError as exc:
            _TRABAJOS.marcar(clave, "rechazado")
            return _rechazo(comando, str(exc))
        tarea = threading.Thread(
            target=_correr,
            args=(
                clave,
                comando,
                directorio or cwd,
                _segundos_enteros(parametros.timeout_ms),
                ruta,
                conversation,
            ),
            daemon=True,
            name=f"mag-shell-segundo-plano-{clave}",
        )
        tarea.start()
        aviso = (
            f"el trabajo {clave} corre en segundo plano: «{comando}». "
            "Cuando acabe se avisa aquí con su código de salida"
        )
        if ruta:
            aviso += f"; su salida completa queda en {ruta}"
        return _observacion(aviso, comando)

    def close(self) -> None:
        cerrar = getattr(self._original, "close", None)
        if callable(cerrar):
            cerrar()

    def interrupt(self) -> None:
        interrumpir = getattr(self._original, "interrupt", None)
        if callable(interrumpir):
            interrumpir()


def _cerrar_si_la_shell_acabo(ejecutor) -> None:
    """Close the session whose shell has ended, so that the next one is new.

    The vendored executor starts again a session that is closed, and says so to
    the agent, but not one whose shell is gone: it refuses every command from
    there on. PowerShell ends with the interrupt that stops its command, and any
    shell with an `exit` of the agent. The session belongs to the innermost
    executor: ours are layers around it, each with the next one inside.
    """

    while (dentro := getattr(ejecutor, "_original", None)) is not None:
        ejecutor = dentro
    sesion = getattr(ejecutor, "_session", None)
    proceso = getattr(getattr(sesion, "terminal", None), "process", None)
    if sesion is not None and proceso is not None and proceso.poll() is not None:
        sesion.close()


def _directorio_pedido(parametros, contexto, cwd) -> str | None:
    """The working directory the action asked for, resolved, or None.

    It is resolved once and used twice: to write the command the shell runs and
    as the directory the vendored bash route is asked for, which is also the one
    its execution gate decides from.
    """

    if not parametros.work_dir or not parametros.work_dir.strip():
        return None
    directorio, _ = directorio_de_trabajo(parametros.work_dir, contexto, cwd)
    return directorio


def _traducida(action, comando, directorio, parametros, ejecutor):
    """The action as the vendored executor has to receive it.

    The working directory becomes part of the command text —the vendored
    session has one directory per session and no parameter of its own— and the
    milliseconds become the seconds of the vendored field.
    """

    segundos = _segundos(parametros.timeout_ms)
    if directorio is None and segundos is None:
        return action
    cambios: dict[str, object] = {}
    if directorio is not None:
        cambios["command"] = _con_directorio(
            comando, directorio, _es_powershell(ejecutor)
        )
    if segundos is not None:
        cambios["timeout"] = segundos
    return action.model_copy(update=cambios)


def _observacion(texto: str, comando: str):
    TerminalObservation = _definicion().TerminalObservation
    # `exit_code=None` is what the vendored observation already means by
    # "still running".
    return TerminalObservation.from_text(text=texto, command=comando, exit_code=None)


def _ruta_gestionada(parametros, conversation, clave) -> str | None:
    """Where the complete output of a background job lands.

    The directory is the vendored one (`env_observation_persistence_dir`); the
    name is the one asked for, or a stable one per job. A name that is not a
    single plain component is refused instead of being quietly rewritten: a path
    the caller did not ask for is a path nobody decided.
    """

    pedido = parametros.output_file
    if pedido is not None and not _NOMBRE.fullmatch(pedido):
        raise ValueError(
            f"«{pedido}» no es un nombre de fichero: la salida gestionada se "
            "escribe en el directorio que la terminal ya usa, con un solo nombre"
        )
    directorio = _directorio_de_salida(conversation)
    if not directorio:
        return None
    nombre = pedido or f"terminal_{clave}.txt"
    return str(Path(directorio) / nombre)


def _directorio_de_salida(conversation) -> str | None:
    estado = getattr(conversation, "state", None)
    ruta = getattr(estado, "env_observation_persistence_dir", None)
    return str(ruta) if ruta else None


def _correr(clave, comando, cwd, segundos, ruta, conversation) -> None:
    """Watch a background job to its end and report it.

    The job runs on the vendored bash route, which already launches commands as
    background tasks and streams their output as events; this only waits for it,
    gathers what it said and says so in the conversation. It runs on a loop of
    its own, so nothing here needs the server's one.
    """

    async def principal():
        from openhands.agent_server.bash_service import get_default_bash_event_service

        servicio = get_default_bash_event_service()
        peticion = _peticion_de_bash()(
            command=comando, cwd=cwd or None, timeout=segundos
        )
        try:
            evento, tarea = await servicio.start_bash_command(peticion)
        except Exception as exc:
            _TRABAJOS.marcar(clave, "rechazado")
            _avisar(
                conversation,
                f"[terminal · segundo plano] el trabajo {clave} («{comando}») no "
                f"llegó a correr: {exc}",
            )
            return
        await tarea
        try:
            pagina = await servicio.search_bash_events(command_id__eq=evento.id)
        except Exception as exc:
            _TRABAJOS.marcar(clave, "acabado")
            _avisar(
                conversation,
                f"[terminal · segundo plano] el trabajo {clave} («{comando}») "
                f"acabó, pero su salida no se pudo leer: {exc}",
            )
            return
        codigo = _codigo_de(pagina.items)
        _TRABAJOS.marcar(clave, "acabado", codigo)
        escrito = _escribir_salida(ruta, _juntar(pagina.items), conversation)
        _avisar(
            conversation,
            f"[terminal · segundo plano] el trabajo {clave} («{comando}») acabó "
            f"con el código {_dicho(codigo)}; {escrito}",
        )

    bucle = asyncio.new_event_loop()
    try:
        bucle.run_until_complete(principal())
    except Exception as exc:
        _TRABAJOS.marcar(clave, "fallido")
        _REGISTRO.warning("el trabajo en segundo plano %s falló: %s", clave, exc)
        _avisar(
            conversation,
            f"[terminal · segundo plano] el trabajo {clave} («{comando}») no pudo "
            f"vigilarse: {exc}",
        )
    finally:
        bucle.close()


def _codigo_de(eventos) -> int | None:
    """The exit code the job ended with, or None if it never said one."""

    codigo = None
    for evento in eventos:
        salida = getattr(evento, "exit_code", None)
        if salida is not None:
            codigo = salida
    return codigo


def _dicho(codigo: int | None) -> str:
    """The exit code as the notice says it, when the job did not give one."""

    return "desconocido" if codigo is None else str(codigo)


def _juntar(eventos) -> str:
    """The whole output of a job, in the order it came out."""

    piezas = []
    for evento in sorted(eventos, key=lambda e: getattr(e, "order", 0)):
        for nombre in ("stdout", "stderr"):
            texto = getattr(evento, nombre, None)
            if texto:
                piezas.append(texto if nombre == "stdout" else f"[stderr] {texto}")
    return "\n".join(piezas)


def _sin_secretos(texto: str, conversation) -> str | None:
    """The text with the conversation's own secrets masked, or None.

    Without a registry to mask with, the file is not written: the guarantee is
    that a registered secret never lands in a managed output file, not that it
    lands masked most of the time.
    """

    registro = getattr(getattr(conversation, "state", None), "secret_registry", None)
    enmascarar = getattr(registro, "mask_secrets_in_output", None)
    if not callable(enmascarar):
        return None
    try:
        return enmascarar(texto)
    except Exception:
        return None


def _escribir_salida(ruta: str | None, texto: str, conversation) -> str:
    if not texto:
        return "su salida quedó vacía"
    if not ruta:
        return "no hay fichero gestionado: la conversación no tiene directorio de observaciones"
    limpio = _sin_secretos(texto, conversation)
    if limpio is None:
        return (
            "no hay fichero gestionado: nadie pudo enmascarar los secretos de la salida"
        )
    recortado = _recortar(limpio)
    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(recortado, encoding="utf-8")
    return f"la salida completa está en {ruta}"


def _recortar(texto: str) -> str:
    """The text with the head and the tail kept, at the cap of a managed file."""

    if len(texto.encode("utf-8")) <= _TOPE_DE_SALIDA:
        return texto
    partido = texto[: _TOPE_DE_SALIDA // 2] + texto[-_TOPE_DE_SALIDA // 2 :]
    return f"{partido}\n[la salida pasaba de {_TOPE_DE_SALIDA} bytes: se recortó por el medio]"


def _avisar(conversation, texto: str) -> None:
    """The completion notice, in the conversation's event stream.

    It goes through `_on_event_with_state_lock` when the conversation has it —
    the vendored door for an event emitted from a thread that is not the run
    loop— and falls back to appending it to the event log.
    """

    if conversation is None:
        return
    try:
        from openhands.sdk.llm import Message, TextContent

        aviso = _mensaje_de_entorno()(
            source="environment",
            llm_message=Message(role="user", content=[TextContent(text=texto)]),
        )
        con_cerrojo = getattr(conversation, "_on_event_with_state_lock", None)
        if callable(con_cerrojo):
            con_cerrojo(aviso)
            return
        estado = getattr(conversation, "state", None)
        append = getattr(estado, "append_event", None)
        if not callable(append):
            return
        append(aviso)
    except Exception as exc:
        _REGISTRO.warning("el aviso de fin del trabajo no se pudo emitir: %s", exc)
