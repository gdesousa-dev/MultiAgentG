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
  the network is touched: no `/v1` hop, no second socket.
- the conversation is `POST /api/conversations` of that same app, with the
  tool set the canvas asks for (`terminal`, `file_editor`, `task_tracker`) and
  the prompt as the initial message with `run: true`. From there the vendored
  service runs the agent and the gate decides each action.
- the app is driven in-process with starlette's `TestClient` (ASGI transport):
  no listening socket, no loopback HTTP, no port. The only network of the run
  is the brain's.

Two decisions of the run, both taken from what the product already does:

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
  the canvas shows.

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

from multiagentg.infrastructure import doctor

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

    asegurar_en_entorno(state_dir, os.environ)
    cargar_claves(state_dir, os.environ)
    os.environ.setdefault("OH_PERSISTENCE_DIR", str(state_dir / "agente"))


def _stored_permission() -> str:
    """The permission mode the state directory has saved."""
    from multiagentg.infrastructure.agent_server import mag_api

    try:
        return str(mag_api.leer_prefs()["agent"]["permission"])
    except mag_api.MagApiError, KeyError, TypeError, ValueError:
        return "preguntar"


def _permission_of_run(requested: str) -> tuple[str, str]:
    """`(used, stored)` permission of the run.

    The requested one wins. Without one, the stored mode is used, except
    `preguntar`: it asks a human, and here there is none to answer, so every
    action would be denied (`MOTIVO_SIN_SUPERVISION` names `automatico` as the
    mode for work with nobody in front of it). The stored value comes back so
    the caller can say what changed.
    """
    stored = _stored_permission()
    if requested:
        return requested, stored
    if stored == "preguntar":
        return "automatico", stored
    return stored, stored


@contextmanager
def _permission_for_run(permission: str) -> Iterator[None]:
    """The permission mode of the state directory holds only while the run does.

    The gate reads the mode from `prefs.toml` on every decision, so the run
    writes it there (the same file `/api/modos` writes) and puts back exactly
    the bytes that were there when it ends. A run interrupted by a kill leaves
    the run's mode behind: the alternative, a second gate path just for this
    command, is the loop of one that this whole module avoids.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    ruta = doctor.default_state_dir() / "prefs.toml"
    previo = ruta.read_bytes() if ruta.exists() else None
    mag_api.guardar_prefs({"agent": {"permission": permission}})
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


def run(
    prompt: str,
    *,
    repo: str = ".",
    state_dir: str | Path | None = None,
    permission: str = "",
    timeout_s: float = TIMEOUT_S,
) -> RunResult:
    """Run the agent's loop over `prompt` in `repo`, and return what it left.

    Raises `HeadlessNotReady` when the run cannot start (no brains.toml, no
    vendored server, a workspace that is not a directory, an empty prompt):
    the message says what is missing and the caller answers with exit code 1.
    """
    _vendor_on_path()
    from multiagentg.infrastructure.agent_server import agent_server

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

    if not agent_server.VENDOR_AVAILABLE:
        detalle = agent_server._vendor_error or "sin detalle"
        raise HeadlessNotReady(
            "el servidor de agentes vendido no está disponible (P-017), y sin él "
            f"no hay bucle de agente que correr: {detalle}"
        )

    from multiagentg.infrastructure.automatizaciones import politica
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )
    from multiagentg.infrastructure.reglas import contexto as reglas_del_repo

    try:
        almacen = load_brain_profiles(estado)
    except BrainProfilesError as e:
        raise HeadlessNotReady(f"sin cerebros configurados en {estado}: {e}") from None
    perfil = almacen.profiles[almacen.default_profile]

    permiso, guardado = _permission_of_run(permission)
    try:
        prompt_completo = reglas_del_repo(trabajo) + texto
    except Exception:
        prompt_completo = texto

    from multiagentg.infrastructure.agent_server.llm_agente import llm_del_perfil

    llm = dict(llm_del_perfil(perfil))

    politica.registrar_raiz_de_corridas(trabajo)
    try:
        with _permission_for_run(permiso):
            return _run_conversation(
                llm=llm,
                prompt=prompt_completo,
                trabajo=trabajo,
                estado=estado,
                timeout_s=timeout_s,
                permiso=permiso,
                guardado=guardado,
            )
    finally:
        politica.retirar_raiz_de_corridas(trabajo)


def _run_conversation(
    *,
    llm: dict[str, str | int | None],
    prompt: str,
    trabajo: Path,
    estado: Path,
    timeout_s: float,
    permiso: str,
    guardado: str,
) -> RunResult:
    """Mount the app, run the conversation to the end and read what it left."""
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.agent_server import agent_server

    token = secrets.token_urlsafe(32)
    app = agent_server.create_app(
        auth_token=token,
        conversations_path=estado / "conversations",
        workspace_path=estado / "workspace",
    )
    sesion = {"X-Session-API-Key": token}
    cuerpo = {
        "agent": {
            "llm": llm,
            "tools": [{"name": nombre} for nombre in TOOLS],
        },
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
        creada = cliente.post("/api/conversations", headers=sesion, json=cuerpo)
        if creada.status_code != 201:
            raise HeadlessNotReady(
                "la conversación no se pudo crear: "
                f"{creada.status_code} {creada.text[:200]}"
            )
        conversacion = str(creada.json()["id"])
        agotado = False
        estado_actual = ""
        inicio = time.monotonic()
        while True:
            actual = cliente.get(
                f"/api/conversations/{conversacion}", headers=sesion
            ).json()
            estado_actual = str(actual.get("execution_status", ""))
            if estado_actual in FINAL_STATUSES:
                break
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
                        break
                    time.sleep(POLL_S)
                break
            time.sleep(POLL_S)
        # The events are read from the vendored route the interface itself uses
        # (`/api/conversations/{id}/events/search`): the same list, with the id
        # in the form the API answers it. Our own route that reads them from
        # disk names the conversation with the undashed UUID of the folder,
        # which is not what the API answers.
        eventos = cliente.get(
            f"/api/conversations/{conversacion}/events/search",
            headers=sesion,
        )
        items = eventos.json().get("items", []) if eventos.status_code == 200 else []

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
    )
