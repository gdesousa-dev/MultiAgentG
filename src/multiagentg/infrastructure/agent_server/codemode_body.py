"""The body the agent's Code Mode tool calls: runtime, catalog, gate and accounting (B-24).

Everything one `execute` run needs, in one place, so the tool registration stays
a call and no step of a run is decided anywhere else —the same split
`imagegen_body`/`imagegen_tool` (B-29) uses:

1. **the policy** is read from the product's own configuration —the `code_mode`
   section of `prefs.toml`, state layer first and a project's `.mag/` layer over
   it (P-120)— from the FILES, the way the monthly budget reads its
   `[presupuesto]` section and the way `image_gen` reads its own: the reader
   `mag_api.leer_prefs` projects only the sections the product announces in
   `PREFS_DEFECTO`, and a section that reader drops is a knob nobody can turn.
   What the policy decides is the FRAME —the size of the script, the seconds it
   may take, the price of ONE run— and never what the run may do.

2. **the gate** decides what the run may do, and it is the same gate every other
   action of the agent passes through, on both halves. The `execute` action
   itself is decided where all of them are: the execution gate the product
   installs on `Agent._requires_user_confirmation` (`gate_ejecucion`), with the
   identity `("execute", "*")` a rule of `permisos.toml` names it by, so denying
   `execute *` removes Code Mode exactly as the reference product documents.
   The DENY half —a rule, a protected path, the `plan` mode, the `pre_tool`
   hook— is applied here with `decidir_herramienta` over that same identity
   before anything runs. Every call the script makes to the catalog or to
   `fetch` is decided too, by the ONE decision function
   `gate_ejecucion.decidir_accion` the agent's own actions go through: a
   command is decided as a command (`decidir_comando`), the rest with their own
   name, their paths and their annotations. A denial is an error the script
   reads and can catch; nothing is skipped silently. What would need a
   CONFIRMATION is refused with its reason, because a tool running inside an
   action cannot open the second confirmation nobody would answer —and an
   unattended automation run gets the reason it already has
   (`politica_de_corridas`). That is the point where Code Mode could become the
   bypass everything else forbids, so it does not become it.

3. **the accounting** is `app.state.uso_v1`: one call per EXECUTED script, with
   the price the policy declares for one run or with none. The instance is
   handed over once, at mount time, and it is THE instance the `/v1` routes
   count with: no second accumulator exists here. A run that is refused, over
   the cap or without a runtime on PATH is not counted: what never ran is not
   in the accounting.

4. **the runtime** is the Node.js on PATH, run as a child process in an
   isolated folder of its own, under a harness this module writes. The harness
   deletes what a Code Mode runtime must not have —timers, `process`,
   Node's own `fetch`— and it installs a resolution hook that refuses EVERY
   module import, built-in included (`import("node:fs")` does not resolve).
   What is left for the script is a scope with three things: the catalog (one
   async function per tool the CONVERSATION's agent has, minus this one), the
   session namespace and `fetch`, which is the product's own page reader
   (`infrastructure/web/fetch.py`), with its destination rules, its caps and
   its "no credential is sent". No `require` reaches the script: it is a
   parameter of the harness module, not a global, and the script is compiled
   with `new Function`, which sees globals only.

**What the run is not.** It is not a shell: it is JavaScript the model writes,
with the agent's tools on the other end of a JSON line protocol (one request
line on the child's stdout, one answer line on its stdin), a deadline that
kills the process, and a folder that is deleted when the run ends.
"""

import contextlib
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from multiagentg.application.command_gate import Accion, Decision, decidir_herramienta
from multiagentg.domain.codemode import CodeModePolicy, CodeModePolicyError
from multiagentg.domain.risk import SecurityRisk

#: The name of the tool, the one the gate and the registry know it by.
TOOL_NAME = "execute"

#: The section of `prefs.toml` (and of a project's `.mag/prefs.toml`) the knobs
#: live in, read from the file because the reader of the product does not
#: project it (see `politica_de_ejecucion`).
SECCION = "code_mode"

#: The folder under the state dir where the run folders live, one per run.
CARPETA = "codemode-runs"

#: How much of the console the model gets back, and how long the host waits
#: for the process to end once the answer is in.
MAX_CONSOLA = 20_000

#: How long the host waits for the process to end after the answer arrived.
CIERRE_S = 5.0

_REGISTRO = logging.getLogger("multiagentg.agent_server")


@dataclass(frozen=True, slots=True)
class Respuesta:
    """What the tool answers with: the text the agent reads, and whether it is
    an error —so a refusal, a killed run and a finished script are told apart."""

    texto: str
    error: bool = False


class _Contabilidad:
    """The one accounting, handed over once at mount time.

    It is the SAME instance the `/v1` routes count with (`app.state.uso_v1`):
    the tool counts a run in the only accumulator the product has, and without
    it a run executes uncounted and the answer says so, which is the honest
    answer for a mount that never wired it.
    """

    def __init__(self) -> None:
        self._uso = None
        self._sesion = None
        self._renombre = None

    def fijar(self, uso=None, sesion=None, renombre=None) -> None:
        if uso is not None:
            self._uso = uso
        if sesion is not None:
            self._sesion = sesion
        if renombre is not None:
            self._renombre = renombre

    @property
    def uso(self):
        return self._uso

    @property
    def sesion(self):
        return self._sesion

    @property
    def renombre(self):
        return self._renombre


_MANO = _Contabilidad()


def fijar_contabilidad(uso) -> None:
    """Hand the tool the accounting the application already has (B-24)."""
    _MANO.fijar(uso=uso)


def fijar_sesion(sesion) -> None:
    """Hand the tool the live session, for the `session.move` of the catalog."""
    _MANO.fijar(sesion=sesion)


def fijar_renombre(renombre) -> None:
    """Hand the tool the rename of a conversation, for `session.rename`.

    It is a callable `(conversation_id, title) -> bool` built at mount time,
    where the mounted app and its vendor services are reachable: the one that
    renames is the conversation service of the vendored server, not a second
    store of names.
    """
    _MANO.fijar(renombre=renombre)


def politica_de_ejecucion(cwd: str | None = None) -> CodeModePolicy:
    """The policy in force for a working directory: state layer, then the project's.

    The section is read from the two files it lives in, the way the monthly
    budget reads `[presupuesto]` (B-34) and the generation of images reads its
    own: `mag_api.leer_prefs` projects only the sections announced in
    `PREFS_DEFECTO`, so a section of `prefs.toml` that reader has never heard
    of would be silent, and a cap nobody can set is not a cap.

    A file that cannot be read, a section that is not a table, or a value that
    is not a knob leaves the DEFAULTS in force —the size, the deadline and the
    no price of a run— and says so in the log, the same side the caps of
    `media.image` and the budget fall to.
    """
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.agent_server.mag_api import CARPETA_MAG

    estado = _seccion_de(doctor.default_state_dir() / "prefs.toml")
    capa: dict[str, Any] = {}
    if cwd:
        capa = _seccion_de(Path(cwd) / CARPETA_MAG / "prefs.toml")
    try:
        # The project layer wins, per key, for the keys it names (P-120).
        return CodeModePolicy.from_dict({**estado, **capa})
    except CodeModePolicyError as exc:
        _REGISTRO.warning("code_mode invalid (%s): defaults in force", exc)
        return CodeModePolicy()


def _seccion_de(ruta) -> dict[str, Any]:
    """The `code_mode` section of one file, or {} when it is not there.

    A file that cannot be read or parsed is not there either: a hand-edited
    file must not stop the product, and the section contributes no keys —the
    same reading `presupuesto` makes of its own section.
    """
    import tomlkit

    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    try:
        documento = tomlkit.parse(texto)
    except ValueError as exc:
        _REGISTRO.warning("%s corrupt (%s): the layer contributes no keys", ruta, exc)
        return {}
    bloque = documento.get(SECCION)
    return dict(bloque) if bloque is not None else {}


def autorizar(cwd: str | None = None) -> Decision:
    """The denial half over the `execute` identity, with `*` as its resource.

    It is the same decision the routes take (`decidir_herramienta` with the
    same context), with the identity a rule of `permisos.toml` names this tool
    by: `("execute", "*")`. A `deny` rule denies in every mode —so denying
    `execute *` removes Code Mode—, the `plan` mode denies it because it runs
    code that is not a read, and a protected path named as an argument of it is
    denied like any other. What the mode would ASK for is asked where every
    other agent action is asked: the execution gate the product installs on
    `Agent._requires_user_confirmation`, before this body runs at all.
    """
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    contexto = gate_ejecucion.current_context(cwd)
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=contexto,
        recurso=(TOOL_NAME, "*"),
        cwd=cwd,
    )


# --- The run -------------------------------------------------------------------


def ejecutar(
    codigo: str,
    *,
    cwd: str | None = None,
    conversacion: Any = None,
) -> Respuesta:
    """One run under the policy in force, or why there is none.

    The order is the decision's order —policy, size, gate, runtime, run,
    accounting— and a refusal at any step leaves nothing behind: no process, no
    folder that survives, no line in the accounting. The answer is one JSON
    object the agent reads: what the script returned, what it wrote to the
    console, how long it took and whether the run was counted.
    """
    if not codigo.strip():
        return Respuesta("the code of an execute call is empty", error=True)
    politica = politica_de_ejecucion(cwd)
    if len(codigo.encode("utf-8")) > politica.max_code_bytes:
        return Respuesta(
            f"the code is over the cap of {politica.max_code_bytes} bytes "
            f"(code_mode.max_code_bytes)",
            error=True,
        )
    decision = autorizar(cwd)
    if decision.accion is Accion.DENEGAR:
        return Respuesta(f"execute denegado: {decision.motivo}", error=True)
    nodo = _binario_de_node()
    if nodo is None:
        return Respuesta(
            "there is no JavaScript runtime on PATH: `execute` needs node",
            error=True,
        )
    carpeta = _carpeta_de_corrida()
    try:
        return _correr(codigo, politica, nodo, carpeta, cwd, conversacion)
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def _binario_de_node() -> str | None:
    """The Node.js executable on PATH, or None when there is none.

    It is looked up on PATH and not installed by the product: a machine
    without node answers that it has no JavaScript runtime, which is true,
    instead of failing inside a subprocess nobody can read.
    """
    import shutil as _shutil

    return _shutil.which("node")


def _carpeta_de_corrida() -> Path:
    """One folder for one run, under the state dir, created empty.

    It is the process's working directory: the runtime reads its own code from
    it and nothing else is written there, and it is deleted when the run ends,
    so a run leaves nothing behind even when it is killed.
    """
    from multiagentg.infrastructure import doctor

    base = doctor.default_state_dir() / CARPETA
    base.mkdir(parents=True, exist_ok=True)
    ruta = base / f"{os.getpid()}-{uuid.uuid4().hex[:12]}"
    ruta.mkdir(parents=True)
    return ruta


def _correr(
    codigo: str,
    politica: CodeModePolicy,
    nodo: str,
    carpeta: Path,
    cwd: str | None,
    conversacion: Any,
) -> Respuesta:
    """The run itself: write the harness and the code, run node, close it."""
    (carpeta / "harness.cjs").write_text(_HARNESS_JS, encoding="utf-8")
    (carpeta / "guard.mjs").write_text(_GUARD_MJS, encoding="utf-8")
    (carpeta / "hook.mjs").write_text(
        _HOOK_MJS.replace("__CARPETA__", carpeta.as_uri()), encoding="utf-8"
    )
    (carpeta / "code.js").write_text(codigo, encoding="utf-8")
    catalogo = _catalogo(conversacion)
    (carpeta / "catalog.json").write_text(
        json.dumps({"herramientas": catalogo}, ensure_ascii=False), encoding="utf-8"
    )
    proceso = _lanzar(nodo, carpeta)
    consola: list[str] = []
    try:
        return _protocolo(
            proceso,
            politica,
            carpeta,
            consola,
            cwd,
            conversacion,
            catalogo,
        )
    finally:
        _cerrar(proceso)


def _lanzar(nodo: str, carpeta: Path) -> Any:
    """The child process: the harness, with the import guard installed.

    It runs with the run folder as its working directory and with no window of
    its own on Windows, the way the sidecar of the desktop app spawns its
    children (`infrastructure/sidecar/manager.py`). The import guard goes in
    `--import`, so it is installed BEFORE the harness and before any script.
    """
    opciones: dict[str, Any] = {
        "cwd": str(carpeta),
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        opciones["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.Popen(
        [
            nodo,
            "--import",
            "./guard.mjs",
            "harness.cjs",
            "code.js",
            "catalog.json",
        ],
        **opciones,
    )


def _protocolo(
    proceso: Any,
    politica: CodeModePolicy,
    carpeta: Path,
    consola: list[str],
    cwd: str | None,
    conversacion: Any,
    catalogo: dict[str, dict[str, str]],
) -> Respuesta:
    """The line protocol, until the script finishes, dies or runs out of time.

    The child asks on its stdout and the host answers on its stdin, one JSON
    line each. stderr is drained on a thread of its own so that a script that
    writes a lot to the console cannot fill a pipe and block the run.
    """
    inicio = time.monotonic()
    plazo = politica.timeout_s
    cola: "list[str]" = []
    cerrojo = threading.Lock()

    def leer_salida() -> None:
        for linea in proceso.stdout:
            with cerrojo:
                cola.append(linea.rstrip("\n"))

    def leer_error() -> None:
        for linea in proceso.stderr:
            with cerrojo:
                if sum(len(x) for x in consola) < MAX_CONSOLA * 4:
                    consola.append(linea.rstrip("\n"))

    hilo_salida = threading.Thread(target=leer_salida, daemon=True)
    hilo_error = threading.Thread(target=leer_error, daemon=True)
    hilo_salida.start()
    hilo_error.start()
    indice = 0
    agotado = False
    try:
        while True:
            restante = plazo - (time.monotonic() - inicio)
            if restante <= 0:
                agotado = True
                break
            with cerrojo:
                if indice < len(cola):
                    linea = cola[indice]
                    indice += 1
                else:
                    linea = None
            if linea is None:
                if proceso.poll() is not None:
                    # The child ended: what is left in the pipe is its last word.
                    with cerrojo:
                        pendientes = cola[indice:]
                    for resto in pendientes:
                        resultado = _responder(
                            resto,
                            consola,
                            cwd,
                            conversacion,
                            catalogo,
                            proceso,
                            politica,
                        )
                        if resultado is not None:
                            return resultado
                    break
                time.sleep(0.02)
                continue
            resultado = _responder(
                linea, consola, cwd, conversacion, catalogo, proceso, politica
            )
            if resultado is not None:
                return resultado
    finally:
        hilo_salida.join(timeout=1.0)
        hilo_error.join(timeout=1.0)
    if agotado:
        return Respuesta(
            json.dumps(
                {
                    "ok": False,
                    "error": f"the script did not finish in {plazo}s: it was killed",
                    "consola": "\n".join(consola)[:MAX_CONSOLA],
                    "tiempo_agotado": True,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            error=True,
        )
    codigo = proceso.returncode if proceso.returncode is not None else -1
    return Respuesta(
        json.dumps(
            {
                "ok": False,
                "error": (
                    f"the runtime ended without an answer (exit code {codigo}); "
                    "the code probably did not parse"
                ),
                "consola": "\n".join(consola)[:MAX_CONSOLA],
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        error=True,
    )


def _responder(
    linea: str,
    consola: list[str],
    cwd: str | None,
    conversacion: Any,
    catalogo: dict[str, dict[str, str]],
    proceso: Any,
    politica: CodeModePolicy,
) -> Respuesta | None:
    """One line from the child: answer its request, or close with its answer.

    A line that is not a request of the protocol —never expected, since the
    harness sends the console to stderr— is kept as part of the console. The
    final line of the script produces the answer of the tool and counts the run
    in the one accounting when it was the script that decided to end.
    """
    try:
        mensaje = json.loads(linea)
    except ValueError:
        consola.append(linea)
        return None
    if not isinstance(mensaje, dict):
        consola.append(linea)
        return None
    tipo = mensaje.get("m")
    if tipo == "fin":
        return _fin(mensaje, consola, politica)
    if tipo != "pedir":
        consola.append(linea)
        return None
    identificador = mensaje.get("id")
    try:
        valor = _atender(
            mensaje.get("tipo"),
            mensaje.get("nombre"),
            mensaje.get("args"),
            cwd,
            conversacion,
            catalogo,
        )
        respuesta = {"m": "responder", "id": identificador, "ok": True, "valor": valor}
    except Exception as exc:  # a refusal is an error the script can catch
        respuesta = {
            "m": "responder",
            "id": identificador,
            "ok": False,
            "error": str(exc) or exc.__class__.__name__,
        }
    _escribir_al_hijo(proceso, respuesta)
    return None


def _escribir_al_hijo(proceso: Any, respuesta: dict[str, Any]) -> None:
    """One answer line on the child's stdin: the other half of the protocol."""
    try:
        proceso.stdin.write(json.dumps(respuesta, ensure_ascii=False) + "\n")
        proceso.stdin.flush()
    except OSError, ValueError:
        # The child is gone: its run ends with the "ended without an answer"
        # error, which is what happened.
        pass


def _fin(
    mensaje: dict[str, Any], consola: list[str], politica: CodeModePolicy
) -> Respuesta:
    """The answer of the tool: what the script returned, and the accounting."""
    contado = _contar(mensaje.get("ok") is True, politica)
    cuerpo: dict[str, Any] = {
        "ok": mensaje.get("ok") is True,
        "valor": mensaje.get("valor"),
        "consola": "\n".join(consola)[:MAX_CONSOLA],
        "contado": contado,
    }
    if mensaje.get("ok") is not True:
        cuerpo["error"] = mensaje.get("error", "the script failed")
    return Respuesta(
        json.dumps(cuerpo, ensure_ascii=False, sort_keys=True),
        error=mensaje.get("ok") is not True,
    )


def _contar(corrio: bool, politica: CodeModePolicy) -> bool:
    """One counted call per EXECUTED script, with the declared price or none."""
    if not corrio:
        return False
    uso = _MANO.uso
    if uso is None:
        # No accounting wired: the run executes uncounted and says so, instead
        # of a second accumulator nobody reads.
        return False
    precio = politica.cost_per_execution
    try:
        uso.contar_consulta(TOOL_NAME, "javascript", precio)
    except Exception as exc:  # the accounting must not break the run
        _REGISTRO.warning("la contabilidad no aceptó la corrida: %s", exc)
        return False
    return True


def _cerrar(proceso: Any) -> None:
    """Close the child: no run outlives the tool call that started it."""
    if proceso.poll() is None:
        proceso.kill()
    with contextlib.suppress(OSError, ValueError):
        if proceso.stdin is not None:
            proceso.stdin.close()
    try:
        proceso.wait(timeout=CIERRE_S)
    except subprocess.TimeoutExpired:
        # This is our child: once killed, wait until the OS reaps it.
        proceso.kill()
        proceso.wait()
    except Exception:
        pass
    # The pipes are closed by hand: an unclosed one is a ResourceWarning on the
    # next collection, and the suite refuses those.
    for flujo in (proceso.stdout, proceso.stderr, proceso.stdin):
        with contextlib.suppress(Exception):
            if flujo is not None:
                flujo.close()


# --- What the script can call ------------------------------------------------


def _catalogo(conversacion: Any) -> dict[str, dict[str, str]]:
    """The catalog: one entry per tool the CONVERSATION's agent has.

    It is the agent's own list, not the whole registry: a tool the model was
    not given is not given to the script either, which is what the reference
    product documents ("the tools it would reach ... deny those tools too if
    the agent should not have them"). MCP tools the conversation opened are
    there, because they are in the agent's list. This tool is not: a script
    that could call `execute` could nest without end.
    """
    nombres = _nombres_del_agente(conversacion)
    return {
        nombre: {"title": nombre}
        for nombre in nombres
        if nombre and nombre != TOOL_NAME
    }


def _nombres_del_agente(conversacion: Any) -> list[str]:
    """The names of the agent of a conversation: its list and its live tools."""
    agente = getattr(getattr(conversacion, "state", None), "agent", None)
    if agente is None:
        return []
    vistos: list[str] = []
    for especificacion in getattr(agente, "tools", None) or ():
        nombre = getattr(especificacion, "name", "")
        if isinstance(nombre, str) and nombre:
            vistos.append(nombre)
    materializadas = getattr(agente, "_tools", None) or {}
    vistos.extend(clave for clave in materializadas if isinstance(clave, str))
    return sorted(set(vistos))


def _atender(
    tipo: Any,
    nombre: Any,
    args: Any,
    cwd: str | None,
    conversacion: Any,
    catalogo: dict[str, dict[str, str]],
) -> Any:
    """One request of the script, answered or refused with its reason.

    The three kinds are the three things the runtime offers. A tool goes
    through the agent's OWN tool definition —the one the agent would call, with
    its ports, its secrets rule and its secret masking— after the decision of
    the gate; `fetch` is the product's page reader; the session namespace is
    the two operations of G-2 over the services that already exist.
    """
    if tipo == "tool":
        return _llamar_herramienta(nombre, args, cwd, conversacion)
    if tipo == "fetch":
        return _leer_pagina(args, cwd)
    if tipo == "session":
        return _operar_sesion(nombre, args, cwd, conversacion)
    raise ValueError(f"unknown request of the runtime: {tipo!r}")


def _llamar_herramienta(
    nombre: Any,
    args: Any,
    cwd: str | None,
    conversacion: Any,
) -> Any:
    """One call to a tool of the catalog: decided, then run by the agent's own
    tool definition."""
    if not isinstance(nombre, str) or not nombre:
        raise ValueError("the name of a tool of the catalog is missing")
    if nombre == TOOL_NAME:
        raise ValueError("code mode cannot call itself: no nested execute")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ValueError("the arguments of a tool are a JSON object")
    definicion = _definicion_de(conversacion, nombre)
    if definicion is None:
        raise ValueError(f"the tool {nombre!r} is not available in this server")
    accion = _accion_de(definicion, args)
    decision = _decision_de_llamada(
        {nombre: definicion},
        SimpleNamespace(tool_name=nombre, action=accion, security_risk=None),
        cwd,
        conversacion,
    )
    if decision is not None:
        raise PermissionError(decision)
    observacion = definicion(accion, conversacion)
    return _texto_de_observacion(observacion)


def _definicion_de(conversacion: Any, nombre: str) -> Any:
    """The tool definition the agent would use for that name, or None.

    The materialized tools the agent already built are first —they are the very
    instances the agent runs, an MCP one included— and a name the conversation
    has not materialized is resolved through the ONE registry resolution path
    the agent uses (`resolve_tool`), so there is no second resolver here.
    """
    agente = getattr(getattr(conversacion, "state", None), "agent", None)
    if agente is None:
        return None
    materializadas = getattr(agente, "_tools", None) or {}
    definicion = materializadas.get(nombre)
    if definicion is not None:
        return definicion
    especificacion = next(
        (
            t
            for t in getattr(agente, "tools", None) or ()
            if getattr(t, "name", "") == nombre
        ),
        None,
    )
    if especificacion is None:
        return None
    # `importlib` and not a `from`: the vendor is not a dependency of the lock
    # —it is the tree under `vendor/`, which the static analyser is told to
    # exclude— and this module must load without it.
    import importlib

    especificacion_tool = importlib.import_module("openhands.sdk.tool")
    registro = importlib.import_module("openhands.sdk.tool.registry")

    parametros = dict(getattr(especificacion, "params", None) or {})
    try:
        resueltas = registro.resolve_tool(
            especificacion_tool.Tool(name=nombre, params=parametros),
            getattr(conversacion, "state", None),
        )
    except Exception as exc:
        raise ValueError(f"the tool {nombre!r} could not be resolved: {exc}") from exc
    for candidata in resueltas:
        if getattr(candidata, "name", "") == nombre:
            return candidata
    return resueltas[0] if resueltas else None


def _accion_de(definicion: Any, args: dict[str, Any]) -> Any:
    """The arguments of the call, validated by the tool's own schema."""
    tipo = getattr(definicion, "action_type", None)
    if tipo is None:
        raise ValueError("that tool declares no action type")
    try:
        return tipo.model_validate(args)
    except Exception as exc:
        raise ValueError(f"the arguments are not valid for this tool: {exc}") from exc


def _decision_de_llamada(
    herramientas: dict[str, Any],
    accion: Any,
    cwd: str | None,
    conversacion: Any,
) -> str | None:
    """The gate over one call of the catalog, with the reason when it does not pass.

    It is `decidir_accion` —the ONE decision the agent's actions go through,
    installed on `Agent._requires_user_confirmation`— with the tool's own name,
    its own paths and its own annotations. A command of the terminal is decided
    as a command, with the classifier of the bash route. A denial and a
    confirmation are both refused here: a tool that runs inside an action
    cannot open a confirmation, and refusing is the only answer that does not
    turn code mode into the bypass the permission rules forbid.
    """
    from multiagentg.infrastructure.agent_server import gate_ejecucion
    from multiagentg.infrastructure.automatizaciones import (
        politica as politica_de_corridas,
    )

    contexto = gate_ejecucion.current_context(cwd)
    decision = gate_ejecucion.decidir_accion(herramientas, accion, contexto, cwd)
    if decision.accion is Accion.DENEGAR:
        return decision.motivo
    if decision.accion is Accion.CONFIRMAR:
        sin_nadie = politica_de_corridas.es_espacio_de_corrida(
            _cwd_de_conversacion(conversacion) or cwd
        )
        if sin_nadie:
            return politica_de_corridas.MOTIVO_SIN_SUPERVISION
        return (
            f"the execution gate would ask for a confirmation ({decision.motivo}); "
            "a tool called from inside a running execute script cannot open one, "
            "so the call is refused"
        )
    return None


def _cwd_de_conversacion(conversacion: Any) -> str | None:
    """The working directory of the conversation, if the state says it."""
    estado = getattr(conversacion, "state", None)
    espacio = getattr(estado, "workspace", None)
    ruta = getattr(espacio, "working_dir", "")
    return str(ruta) if ruta else None


def _texto_de_observacion(observacion: Any) -> str:
    """What the agent would read of an observation, as the text JS gets back."""
    texto = str(getattr(observacion, "text", "") or "")
    if texto.strip():
        return texto
    volcado = getattr(observacion, "model_dump", None)
    if callable(volcado):
        try:
            return json.dumps(volcado(mode="json"), ensure_ascii=False, sort_keys=True)
        except Exception:
            return "(the tool answered with an observation with no text)"
    return "(the tool answered with an observation with no text)"


def _leer_pagina(args: Any, cwd: str | None) -> Any:
    """`fetch`: the product's own page reader, with its rules and its caps.

    It is `infrastructure/web/fetch.py`, the same reader the `webfetch` tool of
    the agent uses (`webfetch_tool`): its destination rules —no local address,
    no cloud metadata, no redirect followed—, its size cap and its "no
    credential of the user is sent" travel with the script, so code mode is not
    a second door to the network. The name of a protected path in the URL is
    denied as an argument of any other tool.
    """
    if not isinstance(args, dict):
        raise ValueError("the arguments of fetch are a JSON object")
    url = args.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("fetch needs a URL")
    from multiagentg.domain.risk import SecurityRisk as Riesgo
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    contexto = gate_ejecucion.current_context(cwd)
    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=Riesgo.MEDIUM,
        contexto=contexto,
        recurso=("webfetch", url),
        cwd=cwd,
    )
    if decision.accion is Accion.DENEGAR:
        raise PermissionError(decision.motivo)
    if decision.accion is Accion.CONFIRMAR:
        raise PermissionError(
            f"the execution gate would ask for a confirmation ({decision.motivo}); "
            "a fetch from inside a running execute script cannot open one, so it "
            "is refused"
        )
    from multiagentg.infrastructure.web.fetch import FetchError, read

    formato = args.get("format", "markdown")
    if not isinstance(formato, str) or not formato.strip():
        formato = "markdown"
    try:
        pagina = read(url.strip(), format=formato)
    except FetchError as exc:
        raise ValueError(str(exc)) from exc
    texto = pagina.text
    if pagina.truncated:
        texto += (
            "\n\n[truncated: the answer was cut at the size cap; ask for a "
            "specific part of the page if you need more]"
        )
    if not texto.strip():
        texto = f"(the page came back with no readable text: {pagina.url})"
    return texto


# --- The session namespace of the catalog (G-2) -------------------------------


def _operar_sesion(
    nombre: Any,
    args: Any,
    cwd: str | None,
    conversacion: Any,
) -> Any:
    """`session.rename` and `session.move`, over the services that already exist.

    `rename` changes the title of a conversation, the current one by default
    and another one when `sessionID` names it, through the conversation service
    of the vendored server —the same service `PATCH /api/conversations/{id}`
    uses, not a second store of names. `move` moves the live session to another
    conversation with its directory as the workspace, through the live session
    record (`sesion_viva`, P-118): what moves is where the app IS, and the
    conversations themselves stay in the server's store, which is the only store
    this product has for them.
    """
    if not isinstance(args, dict):
        raise ValueError("the arguments of a session operation are a JSON object")
    # The current session is the conversation the script runs in: its id is the
    # one the vendored conversation answers for, and it arrives as a UUID, so it
    # is read as text —the same text a `sessionID` of another one carries.
    actual = getattr(getattr(conversacion, "state", None), "id", None) or getattr(
        conversacion, "id", None
    )
    pedido = args.get("sessionID") or actual
    destino = str(pedido).strip() if pedido is not None else ""
    if not destino:
        raise ValueError("no session to operate on: no sessionID and no conversation")
    espacio = _cwd_de_conversacion(conversacion) or cwd
    if nombre == "rename":
        return _renombrar_sesion(destino, args.get("title"), espacio)
    if nombre == "move":
        return _mover_sesion(destino, args.get("directory"), espacio)
    raise ValueError(f"unknown operation of the session namespace: {nombre!r}")


def _renombrar_sesion(destino: str, titulo: Any, cwd: str | None) -> Any:
    """The title of a conversation, changed by the service that owns it."""
    from multiagentg.infrastructure.agent_server import gate_ejecucion
    from multiagentg.infrastructure.agent_server.sesion_viva import (
        id_de_conversacion_valido,
    )

    if not isinstance(titulo, str) or not titulo.strip():
        raise ValueError("rename needs a title")
    titulo = titulo.strip()
    if len(titulo) > 200:
        raise ValueError("the title cannot pass 200 characters")
    if not id_de_conversacion_valido(destino):
        raise ValueError(f"{destino!r} does not name a conversation of this server")
    contexto = gate_ejecucion.current_context(cwd)
    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=contexto,
        recurso=("session_rename", titulo),
        cwd=cwd,
    )
    if decision.accion is not Accion.PERMITIR:
        raise PermissionError(_motivo_de_sesion(decision.motivo, cwd))
    renombre = _MANO.renombre
    if renombre is None:
        raise ValueError("no rename service was wired into this server")
    if not renombre(destino, titulo):
        raise ValueError(f"the conversation {destino!r} could not be renamed")
    return {"renamed": destino, "title": titulo}


def _mover_sesion(destino: str, directorio: Any, cwd: str | None) -> Any:
    """The live session, moved to another conversation with its directory."""
    from multiagentg.infrastructure.agent_server import gate_ejecucion
    from multiagentg.infrastructure.agent_server.sesion_viva import (
        id_de_conversacion_valido,
    )

    if not isinstance(directorio, str) or not directorio.strip():
        raise ValueError("move needs a directory")
    directorio = directorio.strip()
    if not id_de_conversacion_valido(destino):
        raise ValueError(f"{destino!r} does not name a conversation of this server")
    if not Path(directorio).is_dir():
        raise ValueError(f"{directorio!r} is not a directory of this machine")
    contexto = gate_ejecucion.current_context(cwd)
    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=contexto,
        recurso=("session_move", destino),
        cwd=cwd,
    )
    if decision.accion is not Accion.PERMITIR:
        raise PermissionError(_motivo_de_sesion(decision.motivo, cwd))
    sesion = _MANO.sesion
    if sesion is None:
        raise ValueError("no live session was wired into this server")
    sesion.marcar_conversacion(destino, directorio)
    return {"moved": destino, "workspace": directorio}


def _motivo_de_sesion(motivo: str, cwd: str | None) -> str:
    """The refusal of a session operation, with the unattended reason when it is."""
    from multiagentg.infrastructure.automatizaciones import (
        politica as politica_de_corridas,
    )

    if politica_de_corridas.es_espacio_de_corrida(cwd):
        return politica_de_corridas.MOTIVO_SIN_SUPERVISION
    return (
        f"the execution gate would ask for a confirmation ({motivo}); a session "
        "operation called from inside a running execute script cannot open one, "
        "so the call is refused"
    )


# --- The runtime the host writes into the run folder --------------------------


_HARNESS_JS = r"""
"use strict";
// The Code Mode harness, written by mag (B-24). The script that runs below is
// NOT this file: it is compiled from code.js with no access to what this file
// holds. What the script can reach is what this file declares: the catalog,
// the session namespace, fetch and a console that writes to stderr.
const proc = process;
const lectura = require("node:readline").createInterface({ input: proc.stdin });
const disco = require("node:fs");

// A Node runtime brings timers, its own fetch and `process`: a Code Mode script
// has none of them. They are removed here, from the global object, and the
// module imports are refused by the resolution hook the host installed.
delete globalThis.setTimeout;
delete globalThis.clearTimeout;
delete globalThis.setInterval;
delete globalThis.clearInterval;
delete globalThis.setImmediate;
delete globalThis.clearImmediate;
delete globalThis.queueMicrotask;
delete globalThis.fetch;
delete globalThis.Request;
delete globalThis.Response;
delete globalThis.Headers;
delete globalThis.process;

// The console of the script goes to stderr, so stdout stays the protocol.
const consola_propia = proc.stderr;
const a_texto = (v) => {
  if (typeof v === "string") return v;
  try { return JSON.stringify(v); } catch (e) { return String(v); }
};
globalThis.console = {
  log: (...a) => consola_propia.write(a.map(a_texto).join(" ") + "\n"),
  info: (...a) => consola_propia.write(a.map(a_texto).join(" ") + "\n"),
  warn: (...a) => consola_propia.write(a.map(a_texto).join(" ") + "\n"),
  error: (...a) => consola_propia.write(a.map(a_texto).join(" ") + "\n"),
  debug: (...a) => consola_propia.write(a.map(a_texto).join(" ") + "\n"),
  trace: (...a) => consola_propia.write(a.map(a_texto).join(" ") + "\n"),
};

const catalogo = JSON.parse(disco.readFileSync(proc.argv[3], "utf8"));
const codigo = disco.readFileSync(proc.argv[2], "utf8");

const pendings = new Map();
let contador = 0;

function escribir(objeto) {
  return new Promise((resolver, rechazar) => {
    proc.stdout.write(JSON.stringify(objeto) + "\n", (e) =>
      e ? rechazar(e) : resolver()
    );
  });
}

async function pedir(peticion) {
  const id = ++contador;
  await escribir({ m: "pedir", id, ...peticion });
  return new Promise((resolver, rechazar) => pendings.set(id, { resolver, rechazar }));
}

const negativa = (e) => {
  throw new Error(e && e.message ? e.message : String(e));
};

lectura.on("line", (linea) => {
  let respuesta;
  try {
    respuesta = JSON.parse(linea);
  } catch (e) {
    return;
  }
  if (!respuesta || respuesta.m !== "responder") return;
  const par = pendings.get(respuesta.id);
  if (!par) return;
  pendings.delete(respuesta.id);
  if (respuesta.ok) par.resolver(respuesta.valor);
  else par.rechazar(new Error(respuesta.error || "refused"));
});

const herramientas = Object.freeze(
  Object.fromEntries(
    Object.keys(catalogo.herramientas).map((nombre) => [
      nombre,
      async (args) => {
        if (args !== undefined && args !== null) {
          if (typeof args !== "object" || Array.isArray(args)) {
            throw new Error("the arguments of a tool are a JSON object");
          }
        }
        try {
          return await pedir({ tipo: "tool", nombre, args: args || {} });
        } catch (e) {
          negativa(e);
        }
      },
    ])
  )
);

const una_operacion = (nombre) => async (args) => {
  if (args !== undefined && args !== null) {
    if (typeof args !== "object" || Array.isArray(args)) {
      throw new Error("the arguments of an operation are a JSON object");
    }
  }
  try {
    return await pedir({ tipo: "session", nombre, args: args || {} });
  } catch (e) {
    negativa(e);
  }
};

const sesion = Object.freeze({
  rename: una_operacion("rename"),
  move: una_operacion("move"),
});

const fetch = async (url, init) => {
  if (typeof url !== "string" || !url) throw new Error("fetch needs a URL");
  const cuerpo = { url };
  if (init !== undefined && init !== null && typeof init === "object") {
    if (init.method !== undefined) cuerpo.method = init.method;
    if (init.headers !== undefined && init.headers !== null) cuerpo.headers = init.headers;
    if (init.body !== undefined && init.body !== null) cuerpo.body = init.body;
    if (init.format !== undefined) cuerpo.format = init.format;
  }
  try {
    return await pedir({ tipo: "fetch", nombre: "fetch", args: cuerpo });
  } catch (e) {
    negativa(e);
  }
};

function seguro(valor) {
  if (valor === undefined) return "null";
  let texto;
  try {
    texto = JSON.stringify(valor, function (clave, val) {
      if (typeof val === "function" || typeof val === "symbol") {
        return "[not serializable]";
      }
      if (typeof val === "bigint") return val.toString() + "n";
      return val;
    });
  } catch (e) {
    // A cycle is the only failure JSON.stringify reports this way.
    return "[the answer has a cycle and cannot be serialized]";
  }
  if (texto === undefined) texto = "null";
  if (texto.length > 32768) {
    texto = texto.slice(0, 32768) + "… [cut: the answer is over 32768 characters]";
  }
  return texto;
}

async function principal() {
  const compilada = new Function(
    "tools",
    "session",
    "fetch",
    '"use strict";\nreturn (async () => {\n' + codigo + "\n})();"
  );
  const valor = await compilada(herramientas, sesion, fetch);
  const texto = seguro(valor);
  let enviado;
  try {
    // The answer travels as the value itself, not as its serialization, so the
    // host can put it back in one JSON object without double quoting it.
    enviado = JSON.parse(texto);
  } catch (e) {
    enviado = texto;
  }
  await escribir({ m: "fin", ok: true, valor: enviado });
}

principal().catch(async (e) => {
  const detalle = e && e.stack ? e.stack : String(e);
  await escribir({ m: "fin", ok: false, error: String(detalle).slice(0, 4000) });
});
"""


#: The preload the child is started with: it installs the resolution hook
#: before anything else runs, so even a dynamic `import()` of a built-in module
#: does not resolve. It is written to the run folder, so its own URL is the
#: hook the guard installs and the hook lets the three files of the run through
#: while refusing every other specifier.
_GUARD_MJS = 'import { register } from "node:module";\nregister("./hook.mjs", import.meta.url);\n'


_HOOK_MJS = r"""
const CARPETA = "__CARPETA__";
const PROPIOS = new Set([
  CARPETA + "/harness.cjs",
  CARPETA + "/hook.mjs",
  CARPETA + "/guard.mjs",
]);
const GUARD = CARPETA + "/guard.mjs";
export async function resolve(specifier, context, nextResolve) {
  if (PROPIOS.has(specifier)) {
    return nextResolve(specifier, context);
  }
  if (context.parentURL === GUARD) {
    return nextResolve(specifier, context);
  }
  throw new Error(
    "import refused: no module is reachable from a Code Mode script"
  );
}
"""
