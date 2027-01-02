"""`mag run`: the headless run of the agent (P-111).

Layer: infrastructure. It mounts, for one command and one prompt, the SAME
conversation `mag server` sells at `/api/conversations` and lets it run to the
end: tools, edits and the execution gate, exactly as in the rest of the
product. There is no second loop here —the agent loop is the vendored one, and
every action still goes through `gate_ejecucion`, which is installed by
`create_app` itself.

How the run is put together, and what each piece already was:

- the brain comes from `brains.toml` of the state directory and is translated
  to the agent's LLM by `llm_agente.llm_del_perfil` —the same direct profile
  the server seeds when it has no own port to route through. Nothing else on
  the network is touched: no `/v1` hop, no second socket. When the run names a
  declared agent (`--agent`, P-125), the brain is the one the agent's
  definition names in `agents.toml` and the model is resolved by
  `mag_api.modelo_de_agente` over the SAME registry (`BrainProfile`), never
  stored in the agent.
- the conversation is `POST /api/conversations` of that same app, with the
  tool set the canvas asks for (`terminal`, `file_editor`, `task_tracker`) and
  the prompt as the initial message with `run: true`. From there the vendored
  service runs the agent and the gate decides each action.
- the app is driven in-process with starlette's `TestClient` (ASGI transport):
  no listening socket, no loopback HTTP, no port. The only network of the run
  is the brain's.

Three decisions of the run, all taken from what the product already does:

- **Nobody is in front of it.** A headless run cannot answer the confirmation
  tray, so its workspace is registered as an unsupervised run space
  (`automatizaciones.politica`): what the gate would ask about is DENIED with
  that policy's own reason —the agent reads the rejection and keeps going or
  stops— instead of the conversation parking in `waiting_for_confirmation`
  until a timeout. Nothing is silently allowed: `deny` rules, the `plan` agent
  mode, protected paths and the `pre_tool` hook keep deciding as always.
- **The permission mode.** The stored mode is honoured, except `preguntar`,
  which by definition asks a human: with nobody to answer, every action would
  be denied and the run could do nothing. The product's own policy for
  unattended work names `automatico` as the mode for it
  (`politica.MOTIVO_SIN_SUPERVISION`), so that is what a headless run uses
  when the state says `preguntar`. `--permission` fixes the mode of the run
  explicitly; whatever is used is written in the run's own state directory and
  restored when the run ends, so a one-shot run does not change the setting
  the canvas shows. A DECLARED agent is the exception (P-125): its definition
  already carries its permission mode, and substituting `preguntar` for
  `automatico` would give it more than it declares, so a run of a declared
  agent uses exactly what its definition says. The mode reported is the one the
  gate enforces: when the definition, the project's `.mag/` or the
  system fixes it, `--permission` does not change it and the notice says so.
- **The declared agent.** `--agent` names an entry of `agents.toml`. An agent
  that is not declared there —or a manifest that does not resolve— never runs:
  it would run with permissions nobody declared, so the run refuses with its
  reason before touching the vendor. While the run lasts, its definition is
  the one the gate reads (`agent.definition` in `prefs.toml`, restored like the
  mode), so its mode, its permission mode and ITS rules decide every action,
  and its tool set is narrowed to what it declares. Without `--agent` the run
  is the profile the product ships for the stored execution (`build` or
  `plan`), the same one the gate and the server select, with the run's
  permission mode and whatever the user declared over it.

The exit code says how the run ended: 0 finished, 3 the gate is waiting for a
confirmation, 4 error or stuck, 5 the timeout was reached (the conversation is
interrupted), and 1 when the run could not even start.
"""

import contextlib
import json
import os
import secrets
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from multiagentg.application.command_gate import motivo_de_rechazo
from multiagentg.domain.agent_def import (
    AgentDefinition,
    AgentInvocation,
    can_be_invoked,
)
from multiagentg.domain.brain import BrainProfile
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.tool_set import UnknownTool, parse_choice
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.agent_server.tool_set_mount import TAG, offered_here

#: The agent's tool set: the one the canvas asks for a code agent
#: (`vendor/agent-canvas/src/api/agent-server-adapter.ts`, `DEFAULT_TOOL_NAMES`),
#: minus the browser, which the product retired (P-028).
TOOLS = ("terminal", "file_editor", "task_tracker")

#: Seconds between two reads of the conversation's status.
POLL_S = 0.5

#: Default ceiling of a run.
TIMEOUT_S = 600.0

#: `execution_status` that do not move on their own: the run is over.
FINAL_STATUSES = (
    "finished",
    "waiting_for_confirmation",
    "error",
    "stuck",
    "idle",
)

#: Exit code when the run neither finished nor hit the timeout: `error`,
#: `stuck`, or a status nobody waited for.
NO_COMPLETADO = 4


class HeadlessNotReady(RuntimeError):
    """The run cannot start: no brains.toml, no vendor, no workspace, no prompt."""


@dataclass(frozen=True, slots=True)
class RunResult:
    """What the run left: machine-readable, and enough to continue by hand."""

    status: str
    text: str
    conversation_id: str
    messages: tuple[dict[str, str], ...]
    blocked: tuple[str, ...]
    permission: str
    stored_permission: str
    timed_out: bool = False
    #: The declared agent of the run (P-125), or empty when it ran with no
    #: definition of its own, with the product's stored settings.
    agent: str = ""
    #: What fixes `permission` when it is not the mode the run asked for, or
    #: empty: `--permission` cannot change it then.
    permission_fixed_by: str = ""
    #: What the project declares and was held back for being looser than what
    #: governs without it (ADR-0086): files and keys, no values.
    held_back: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """True when the agent finished the turn by itself."""
        return self.status == "finished" and not self.timed_out

    def exit_code(self) -> int:
        """The process exit code: 0 completed, one code per way of not doing it."""
        if self.timed_out:
            return 5
        if self.status == "finished":
            return 0
        if self.status == "waiting_for_confirmation":
            return 3
        return NO_COMPLETADO

    def as_json(self) -> str:
        """The result as one JSON line: what a pipe or a CI reads."""
        return json.dumps(
            {
                "ok": self.ok,
                "status": self.status,
                "text": self.text,
                "conversation_id": self.conversation_id,
                "messages": list(self.messages),
                "blocked": list(self.blocked),
                "permission": self.permission,
                "agent": self.agent,
                "timed_out": self.timed_out,
            },
            ensure_ascii=False,
        )


def _vendor_root() -> Path | None:
    """The `vendor/` root with the vendored SDK, if it is materialized.

    Same contract as `cli._vendor_dir`: the `_vendor` the wheel packs inside
    itself first, then the `vendor/` of a source checkout. It lives here and
    kept here, and not reached from `presentation`, because that layer sits ABOVE this
    one (R2 of `mag capas`), and a local copy of a two-candidate search is
    cheaper than an import that points upwards.
    """
    base = Path(__file__).resolve()
    empaquetado = base.parents[2] / "_vendor"
    if (empaquetado / "openhands").is_dir():
        return empaquetado
    for parent in base.parents:
        candidate = parent / "vendor"
        if (candidate / "openhands").is_dir():
            return candidate
    return None


def _vendor_on_path() -> None:
    """`vendor/` on `sys.path`, for callers that import this module directly.

    `agent_server` measures at import time whether the vendor is importable
    (`VENDOR_AVAILABLE`), so whoever imports this module must have the path
    already in place: the CLI does it in `_run_headless` before the import, the
    same order `mag server` follows (P-017). This is the second, redundant
    chance for a caller that arrives through another door.
    """
    vendor = _vendor_root()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))


def _prepare_environment(state_dir: Path) -> None:
    """Keys in the environment and the vendored store under one state.

    The two other things `mag server` fixes before importing the vendor: the
    vendored store lives inside the state directory instead of `~/.openhands`
    (P-027), and the provider keys —also the ones the vault keeps protected by
    the system— go into the environment of this process, the only place
    `resolve_api_key` reads them from (P-030).
    """
    os.environ["MULTIAGENTG_HOME"] = str(state_dir)
    from multiagentg.infrastructure.clave_secretos import (
        asegurar_en_entorno,
        cargar_claves,
    )
    from multiagentg.infrastructure.launch_environment import recording

    with recording(os.environ):
        asegurar_en_entorno(state_dir, os.environ)
        cargar_claves(state_dir, os.environ)
    os.environ.setdefault("OH_PERSISTENCE_DIR", str(state_dir / "agente"))


def _stored_permission() -> str:
    """The permission mode the state directory has saved."""
    from multiagentg.infrastructure.agent_server import mag_api

    try:
        return str(mag_api.leer_prefs()["agent"]["permission"])
    except mag_api.MagApiError, KeyError, TypeError, ValueError:
        return str(mag_api.prefs_de_reserva()["agent"]["permission"])


def _agente_declarado(
    nombre: str, estado: Path, trabajo: Path | None = None
) -> AgentDefinition:
    """The declared definition of the run's agent, or the refusal with its reason.

    An agent that is not in `agents.toml` —or a manifest that does not resolve—
    never runs (P-125): it would run with permissions nobody declared, so the
    refusal carries its reason and happens before anything is mounted. Neither
    does one its own configuration level removed (`disabled`): it is not that it
    is missing, it is that its level took it out, and the run says which of the
    two it was. The validation is not repeated here: `mag_api.leer_agentes`
    already refuses a malformed manifest, an unknown field and a brain or model
    that does not resolve, each with its reason.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    try:
        agentes = mag_api.leer_agentes(
            estado, str(trabajo) if trabajo is not None else None
        )
    except mag_api.MagApiError as exc:
        raise HeadlessNotReady(
            f"agents.toml no da un agente utilizable: {exc}"
        ) from None
    defn = agentes.get(nombre)
    if defn is None:
        raise HeadlessNotReady(f"el agente {nombre!r} no está declarado en agents.toml")
    if defn.disabled:
        raise HeadlessNotReady(
            f"el agente {nombre!r} está deshabilitado en su definición: no corre con él"
        )
    if not can_be_invoked(defn.mode, AgentInvocation.PRIMARY):
        raise HeadlessNotReady(
            mag_api.wrong_invocation(nombre, defn.mode, AgentInvocation.PRIMARY)
        )
    return defn


def _implicit_agent(
    permission: str, estado: Path, trabajo: Path
) -> AgentDefinition | None:
    """The shipped profile of a run that names no agent, or None without one.

    It is the gate's own selection, judged before anything is mounted: a profile
    the user disabled, or a declaration of it that does not hold, is refused with
    its reason instead of starting a run whose every action is denied.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    try:
        execution = AgentMode(mag_api.leer_prefs(str(trabajo))["agent"]["mode"])
        defn = mag_api.implicit_agent(
            execution, PermissionMode(permission), estado, str(trabajo)
        )
        if defn is not None:
            mag_api.check_invocation(defn, AgentInvocation.PRIMARY)
    except (mag_api.MagApiError, KeyError, ValueError) as exc:
        raise HeadlessNotReady(f"the run has no agent to run as: {exc}") from None
    return defn


def _es_del_usuario(nombre: str, estado: Path) -> bool:
    """Whether the agent is declared without the project, and not only by it."""
    from multiagentg.infrastructure.agent_server import mag_api

    return not nombre or nombre in mag_api.leer_agentes(estado)


def _chosen_tools(text: str) -> tuple[str, ...]:
    """The `--tools` of a run, or none; an unknown name is refused."""
    if not text:
        return ()
    try:
        return parse_choice(text)
    except UnknownTool as exc:
        raise HeadlessNotReady(str(exc)) from None


def _narrowed(tools: tuple[str, ...], chosen: tuple[str, ...]) -> tuple[str, ...]:
    """What `--tools` keeps of the run's set; an empty result is refused."""
    kept = tuple(name for name in tools if name in chosen)
    if not kept:
        raise HeadlessNotReady(
            "--tools leaves no tool of the run (" + ", ".join(tools) + ")"
        )
    return kept


def _herramientas_de_la_corrida(
    declarado: AgentDefinition | None,
    disponibles: tuple[str, ...] = TOOLS,
) -> tuple[str, ...]:
    """The run's tool set, narrowed to what the agent declares (P-125).

    With no declared `tools` the run keeps its own set, as always. With one,
    the agent gets its declaration ∩ the run's set and nothing else: a declared
    agent never gets more than it declares. If it declares none of the run's
    tools it has no way to work here, and that is refused with its reason
    instead of silently widening the declaration.
    """
    if declarado is None or not declarado.tools:
        return disponibles
    propias = tuple(nombre for nombre in disponibles if nombre in declarado.tools)
    if not propias:
        raise HeadlessNotReady(
            "la definición del agente no declara ninguna herramienta de la "
            "corrida (" + ", ".join(disponibles) + ")"
        )
    return propias


def _llm_de_la_corrida(
    declarado: AgentDefinition | None,
    perfil: BrainProfile,
    estado: Path,
    trabajo: Path | None = None,
) -> dict:
    """The agent's LLM for this run: the declared agent's brain, or the default one.

    With a declared agent, its definition names the brain profile and,
    optionally, one of its active models; `mag_api.modelo_de_agente` resolves
    both over the registry (`BrainProfile` is the single source of truth) with
    the same translation the server seeds the agent's LLM with. Without one,
    the stored default profile, as before.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    if declarado is None:
        from multiagentg.infrastructure.agent_server.llm_agente import llm_del_perfil

        return dict(llm_del_perfil(perfil))
    return dict(
        mag_api.modelo_de_agente(
            declarado.name,
            base=estado,
            cwd=str(trabajo) if trabajo is not None else None,
        )
    )


def _con_esfuerzo(llm: dict, effort: str) -> dict:
    """The run's LLM dict with the reasoning effort overridden, or unchanged.

    `--effort` is the quick selector (parity row 97): the profile still
    declares the default, and one run can ask for more or less thinking
    without editing `brains.toml`. The value is free text because each
    provider spells its levels its own way; an empty one changes nothing.
    """
    valor = effort.strip()
    if not valor:
        return llm
    return {**llm, "reasoning_effort": valor}


def _permission_of_run(
    requested: str, declarado: AgentDefinition | None = None, *, propio: bool = True
) -> tuple[str, str]:
    """`(used, stored)` permission of the run.

    The requested one wins. Without one, the stored mode is used, except
    `preguntar`: it asks a human, and here there is none to answer, so every
    action would be denied (`MOTIVO_SIN_SUPERVISION` names `automatico` as the
    mode for work with nobody in front of it). The stored value comes back so
    the caller can say what changed.

    A declared agent (P-125) does not get that substitution: its definition
    already says which mode it runs with, and `automatico` would be more than
    it declares. Its own mode is used unless the run asks for another one. When
    it is not the user's (`propio`) but only the project's, that mode is no more
    than a claim of the repository: the user's own for the run is a limit of it.
    """
    stored = _stored_permission()
    if requested:
        return requested, stored
    del_usuario = "automatico" if stored == "preguntar" else stored
    if declarado is None:
        return del_usuario, stored
    if propio:
        return declarado.permission.value, stored
    orden = list(PermissionMode)
    return (
        min(declarado.permission, PermissionMode(del_usuario), key=orden.index).value,
        stored,
    )


@contextmanager
def _permission_for_run(permission: str, definicion: str = "") -> Iterator[None]:
    """The permission mode —and the declared agent— of the state directory holds
    only while the run does.

    The gate reads the mode and the agent from `prefs.toml` on every decision,
    so the run writes them there (the same file `/api/modos` writes) and puts
    back exactly the bytes that were there when it ends. A run interrupted by a
    kill leaves the run's mode behind: the alternative, a second gate path just
    for this command, is the loop of one that this whole module avoids.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    ruta = doctor.default_state_dir() / "prefs.toml"
    previo = ruta.read_bytes() if ruta.exists() else None
    mag_api.guardar_prefs(
        {"agent": {"permission": permission, "definition": definicion}}
    )
    try:
        yield
    finally:
        try:
            if previo is None:
                ruta.unlink(missing_ok=True)
            else:
                ruta.write_bytes(previo)
        except OSError:
            pass


def _permission_in_force(trabajo: Path, written: str) -> tuple[str, str]:
    """`(mode, what fixes it)`: the permission mode the gate enforces in this run.

    To be read inside `_permission_for_run`. The run writes its mode in the state
    file, and the project, the agent's definition and the system come after it:
    the mode reported is the one the gate reads, not the one that was written.
    What fixes it is empty when they are the same.
    """
    from multiagentg.infrastructure.agent_server import gate_ejecucion, mag_api

    contexto = gate_ejecucion.leer_contexto(str(trabajo))
    en_vigor = contexto.permiso.value
    if en_vigor == written or motivo_de_rechazo(contexto) is not None:
        return written, ""
    if mag_api.agente_de_sistema().get("permission") == en_vigor:
        return en_vigor, "the system configuration"
    sin_proyecto = gate_ejecucion.leer_contexto()
    if (
        motivo_de_rechazo(sin_proyecto) is None
        and sin_proyecto.permiso.value != en_vigor
    ):
        return en_vigor, "the project's .mag/"
    return en_vigor, "the definition of the agent"


def _held_back(trabajo: Path) -> tuple[str, ...]:
    """What the project of this run declares and is not in force, to say it."""
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    cwd = str(trabajo)
    return gate_ejecucion.retenido_en(cwd, gate_ejecucion.leer_contexto(cwd))


def prompt_of(args_prompt: Sequence[str]) -> str:
    """The prompt: the words of argv, or everything that comes through stdin.

    Raises `HeadlessNotReady` when there are no words and nobody can type: a
    console as standard input is a person waiting, not a pipe.
    """
    if args_prompt:
        return " ".join(args_prompt).strip()
    if sys.stdin.isatty():
        raise HeadlessNotReady(
            'no hay prompt: pásalo como argumento (mag run "lista src/") o por '
            'la entrada estándar (echo "lista src/" | mag run)'
        )
    return sys.stdin.read().strip()


def _assistant_texts(items: list[dict]) -> list[dict[str, str]]:
    """The assistant's messages of the transcript, in order, with their text."""
    salida = []
    for evento in items:
        if evento.get("kind") != "MessageEvent":
            continue
        mensaje = evento.get("llm_message")
        if not isinstance(mensaje, dict) or mensaje.get("role") != "assistant":
            continue
        contenido = mensaje.get("content")
        if not isinstance(contenido, list):
            continue
        texto = "".join(
            parte.get("text", "")
            for parte in contenido
            if isinstance(parte, dict) and parte.get("type") == "text"
        ).strip()
        if texto:
            salida.append({"role": "assistant", "text": texto})
    return salida


def _blocked_reasons(items: list[dict]) -> tuple[str, ...]:
    """Why the gate (or the user) rejected something, as the agent read it."""
    return tuple(
        str(evento.get("rejection_reason", ""))
        for evento in items
        if evento.get("kind") == "UserRejectObservation"
        and str(evento.get("rejection_reason", "")).strip()
    )


def _run_has_settled(app, conversacion: str) -> bool:
    """Whether the vendored run task has flushed its final events and stopped.

    REST can report a terminal status while the run task is still executing a
    stop hook or publishing events. The task is cleared only after that work,
    so a terminal REST status alone is not a completion condition.
    """
    servicio = getattr(app.state, "conversation_service", None)
    vivos = getattr(servicio, "_event_services", None) or {}
    event_service = vivos.get(UUID(conversacion))
    if event_service is None:
        return False
    tarea = getattr(event_service, "_run_task", None)
    return tarea is None or tarea.done()


def _event_items(cliente, conversacion: str, sesion: dict[str, str]) -> list[dict]:
    """Read the same event route the interface uses, with the API's id form."""
    eventos = cliente.get(
        f"/api/conversations/{conversacion}/events/search",
        headers=sesion,
    )
    return eventos.json().get("items", []) if eventos.status_code == 200 else []


def run(
    prompt: str,
    *,
    repo: str = ".",
    state_dir: str | Path | None = None,
    permission: str = "",
    agent: str = "",
    timeout_s: float = TIMEOUT_S,
    tools: str = "",
    resume: str = "",
<<<<<<< HEAD
    effort: str = "",
=======
    on_events=None,
>>>>>>> origin/main
) -> RunResult:
    """Run the agent's loop over `prompt` in `repo`, and return what it left.

    `agent` names an entry of `agents.toml` (P-125). With one, the run is THAT
    agent: its brain's model, its mode, its permission mode, its rules and its
    tools, or it does not run at all —an agent that is not declared there is
    refused with its reason before anything is mounted.

    Raises `HeadlessNotReady` when the run cannot start (no brains.toml, no
    vendored server, a workspace that is not a directory, an empty prompt, an
    agent that is not declared): the message says what is missing and the
    caller answers with exit code 1.
    """
    _vendor_on_path()
    from multiagentg.infrastructure.agent_server import agent_server, mag_api

    texto = prompt.strip()
    if not texto:
        raise HeadlessNotReady("el prompt está vacío")
    trabajo = Path(repo).expanduser()
    if not trabajo.is_dir():
        raise HeadlessNotReady(
            f"el repo de trabajo no existe o no es un directorio: {trabajo}"
        )
    trabajo = trabajo.resolve()

    estado = Path(state_dir).expanduser() if state_dir else doctor.default_state_dir()
    _prepare_environment(estado)

    from multiagentg.infrastructure.automatizaciones import politica

    # The run space is registered before anything asks the gate: the
    # credential of a command account is one of those asks (B-09), and it
    # happens while the run's LLM is built, long before the first action of
    # the agent. With nobody in front of a headless run, that ask is DENIED
    # with the policy's own reason instead of parking the run.
    politica.registrar_raiz_de_corridas(trabajo)
    try:
        chosen = _chosen_tools(tools)
        # The declared agent is resolved BEFORE the vendor is even looked for
        # (P-125): an agent that is not in `agents.toml` must be refused with
        # its reason wherever the vendor is, and the refusal cannot depend on
        # it.
        definicion = agent.strip()
        declarado = (
            _agente_declarado(definicion, estado, trabajo) if definicion else None
        )

        if not agent_server.VENDOR_AVAILABLE:
            detalle = agent_server._vendor_error or "sin detalle"
            raise HeadlessNotReady(
                "el servidor de agentes vendido no está disponible (P-017), y sin él "
                f"no hay bucle de agente que correr: {detalle}"
            )

        from multiagentg.infrastructure.agent_server.instrucciones import (
            encabezado as instrucciones_del_proyecto,
        )
        from multiagentg.infrastructure.brain_profiles.profiles import (
            BrainProfilesError,
            load_brain_profiles,
        )
        from multiagentg.infrastructure.reglas import contexto as reglas_del_repo

        try:
            almacen = load_brain_profiles(estado)
        except BrainProfilesError as e:
            raise HeadlessNotReady(
                f"sin cerebros configurados en {estado}: {e}"
            ) from None
        perfil = almacen.profiles[almacen.default_profile]

        _aplicar_cuentas(estado, trabajo, almacen.profiles)

        permiso, guardado = _permission_of_run(
            permission, declarado, propio=_es_del_usuario(definicion, estado)
        )
        try:
            prompt_completo = (
                instrucciones_del_proyecto(trabajo) + reglas_del_repo(trabajo) + texto
            )
        except Exception:
            prompt_completo = texto

        if declarado is not None:
            llm = _llm_de_la_corrida(declarado, perfil, estado, trabajo)
            herramientas = _herramientas_de_la_corrida(
                declarado, offered_here(str(trabajo), attended=False)
            )
        else:
            integrado = _implicit_agent(permiso, estado, trabajo)
            if integrado is None:
                llm = _llm_de_la_corrida(None, perfil, estado, trabajo)
            else:
                permiso = integrado.permission.value
                llm = mag_api.modelo_de_definicion(
                    integrado, base=estado, cwd=str(trabajo)
                )
            herramientas = _herramientas_de_la_corrida(
                integrado, offered_here(str(trabajo), attended=False)
            )

        llm = _con_esfuerzo(llm, effort)

        if chosen:
            herramientas = _narrowed(herramientas, chosen)

        with _permission_for_run(permiso, definicion):
            permiso, fijado_por = _permission_in_force(trabajo, permiso)
            return _run_conversation(
                llm=llm,
                prompt=prompt_completo,
                user_prompt=texto,
                resume=resume.strip(),
                trabajo=trabajo,
                estado=estado,
                timeout_s=timeout_s,
                permiso=permiso,
                guardado=guardado,
                fijado_por=fijado_por,
                retenido=_held_back(trabajo),
                herramientas=herramientas,
                agente=definicion,
                on_events=on_events,
            )
    finally:
        politica.retirar_raiz_de_corridas(trabajo)


def _aplicar_cuentas(estado: Path, trabajo: Path, perfiles: dict) -> None:
    """The active account of each provider answers under its profile's variable (B-09).

    It happens with the run space already registered and BEFORE the run's LLM
    is built, because `resolve_api_key` reads the key from the environment:
    the variable the profile declares is filled here or nowhere. A command
    account is asked of the gate with this workspace, so an unsupervised run
    gets the policy's own refusal instead of a parked wait, and the variable
    is left alone, with the reason in the log.
    """
    from multiagentg.infrastructure.agent_server.puerta_de_cuentas import (
        autorizar_comando_de_cuenta,
    )
    from multiagentg.infrastructure.cerebros import cuentas
    from multiagentg.infrastructure.launch_environment import recording

    with recording(os.environ):
        cuentas.aplicar_a_entorno(
            estado,
            os.environ,
            perfiles,
            cwd=str(trabajo),
            autorizar=autorizar_comando_de_cuenta,
        )


def _run_conversation(
    *,
    llm: dict[str, str | int | None],
    prompt: str,
    trabajo: Path,
    estado: Path,
    timeout_s: float,
    permiso: str,
    guardado: str,
    fijado_por: str = "",
    retenido: tuple[str, ...] = (),
    herramientas: tuple[str, ...] = TOOLS,
    agente: str = "",
    user_prompt: str = "",
    resume: str = "",
    on_events=None,
) -> RunResult:
    """Mount the app, run the conversation to the end and read what it left.

    With `resume`, the prompt is added to that existing conversation instead of
    creating a new one, so it keeps its history, its agent settings and its id.
    `user_prompt` is the bare prompt then: the project's instructions are not
    repeated to a conversation that already has them. `on_events`, when given,
    is called with each batch of events the turn produces as they appear
    (`--events`): the caller sees progress live instead of only the final text.
    """
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.agent_server import agent_server
    from multiagentg.infrastructure.mcp import configuracion

    token = secrets.token_urlsafe(32)
    app = agent_server.create_app(
        auth_token=token,
        conversations_path=estado / "conversations",
        workspace_path=estado / "workspace",
    )
    sesion = {"X-Session-API-Key": token}
    agente_pedido: dict[str, object] = {
        "llm": llm,
        "tools": [{"name": nombre} for nombre in herramientas],
    }
    # The user's MCP servers, Engram among them, read after the server seeded
    # its store: the same ones the interface sends.
    if servidores := configuracion.para_una_conversacion():
        agente_pedido["mcp_config"] = servidores
    cuerpo = {
        "agent": agente_pedido,
        "tags": {TAG: ",".join(herramientas)},
        "workspace": {"working_dir": str(trabajo)},
        "initial_message": {
            "role": "user",
            "content": [{"type": "text", "text": prompt}],
            "run": True,
        },
        "autotitle": False,
        "worktree": False,
    }

    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as cliente:
        antes = 0
        if resume:
            existente = cliente.get(f"/api/conversations/{resume}", headers=sesion)
            if existente.status_code != 200:
                raise HeadlessNotReady(
                    f"la conversación {resume} no existe: "
                    f"{existente.status_code} {existente.text[:200]}"
                )
            conversacion = resume
            antes = len(_event_items(cliente, conversacion, sesion))
            enviado = cliente.post(
                f"/api/conversations/{conversacion}/events",
                headers=sesion,
                json={
                    "role": "user",
                    "content": [{"type": "text", "text": user_prompt or prompt}],
                    "run": True,
                },
            )
            if enviado.status_code not in (200, 201, 202):
                raise HeadlessNotReady(
                    "el mensaje no se pudo enviar a la conversación: "
                    f"{enviado.status_code} {enviado.text[:200]}"
                )
        else:
            creada = cliente.post("/api/conversations", headers=sesion, json=cuerpo)
            if creada.status_code != 201:
                raise HeadlessNotReady(
                    "la conversación no se pudo crear: "
                    f"{creada.status_code} {creada.text[:200]}"
                )
            conversacion = str(creada.json()["id"])
        # Streaming starts after whatever the conversation already had, so a
        # resumed turn only emits its own events.
        vistos = antes

        def leer() -> list[dict]:
            nonlocal vistos
            actuales = _event_items(cliente, conversacion, sesion)
            if on_events is not None and len(actuales) > vistos:
                on_events(tuple(actuales[vistos:]))
                vistos = len(actuales)
            return actuales

        agotado = False
        estado_actual = ""
        items: list[dict] = []
        inicio = time.monotonic()
        while True:
            actual = cliente.get(
                f"/api/conversations/{conversacion}", headers=sesion
            ).json()
            estado_actual = str(actual.get("execution_status", ""))
            if estado_actual in FINAL_STATUSES:
                # A terminal status is advisory until the run task has flushed
                # its final events. Read on every poll: this is a bounded
                # condition, not a second read or an arbitrary settling sleep.
                # On a resumed turn the status may still be the previous turn's
                # final one until the new turn starts, hence the event count.
                items = leer()
                if (not resume or len(items) > antes) and _run_has_settled(
                    app, conversacion
                ):
                    break
            elif on_events is not None:
                leer()
            if time.monotonic() - inicio > timeout_s:
                agotado = True
                # The run is over: the agent is told to stop, and its last
                # status is read once it settles.
                with contextlib.suppress(Exception):
                    cliente.post(
                        f"/api/conversations/{conversacion}/interrupt",
                        headers=sesion,
                    )
                for _ in range(20):
                    actual = cliente.get(
                        f"/api/conversations/{conversacion}", headers=sesion
                    ).json()
                    estado_actual = str(actual.get("execution_status", ""))
                    if estado_actual in FINAL_STATUSES:
                        items = leer()
                        if _run_has_settled(app, conversacion):
                            break
                    time.sleep(POLL_S)
                break
            time.sleep(POLL_S)

    mensajes = _assistant_texts(items)
    return RunResult(
        status=estado_actual,
        text=mensajes[-1]["text"] if mensajes else "",
        conversation_id=conversacion,
        messages=tuple(mensajes),
        blocked=_blocked_reasons(items),
        permission=permiso,
        stored_permission=guardado,
        timed_out=agotado,
        agent=agente,
        permission_fixed_by=fijado_por,
        held_back=retenido,
    )
