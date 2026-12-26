"""The body the agent's image tool calls: policy, gate, accounting and ports (B-29).

Everything a generation needs, in one place, so the tool registration stays a
call and no step of a generation is decided anywhere else:

1. **the policy** is read from the product's own configuration —the `image_gen`
   section of `prefs.toml`, state layer first and a project's `.mag/` layer over
   it (P-120)— from the FILES, the way the monthly budget reads its
   `[presupuesto]` section (`presupuesto.budget_in_force`, B-34): the reader
   `mag_api.leer_prefs` projects only the sections the product announces in
   `PREFS_DEFECTO`, and a section that reader drops is a knob nobody can turn.
   The two layers are the same files and the same precedence every other knob
   uses; there is no second configuration store here.
2. **the gate** decides what may be refused: the decision is
   `application.command_gate.decidir_herramienta` with the tool's own name and
   the save path as its operand —the same `(tool, input)` mechanism the
   `read`/`edit` paths, the MCP identity (P-042) and our own `webfetch` (P-117)
   use— read from the same `ContextoDePuerta` the routes read. A `deny` rule of
   `permisos.toml` denies it in every mode, the protected paths of the context
   (P-075) deny it whatever the rules say, and the `plan` mode denies it because
   it writes a file. What the mode would ASK for is not asked here: an agent
   action is already asked, once, by the execution gate the product installs on
   `Agent._requires_user_confirmation` (`gate_ejecucion`), and a tool cannot
   open a second confirmation nobody would answer —so a confirmation the vendor
   already granted is honoured, and nothing is asked twice.
3. **the accounting** is `app.state.uso_v1`: one call per answered generation,
   with the price the policy declares for one image or with none. The instance
   is handed over once, at mount time, and it is THE instance the `/v1` routes
   count with: no second accumulator exists here.
4. **the ports** are the ones the pipeline declares: the provider's client from
   the closed registry (which ships empty: no image service is approved), the
   ledger over that accounting, and the completion notice of a background job
   in the conversation's event stream.

A generation that is off, refused or malformed does not leave the machine, does
not write a file and is not counted: what nobody was charged for is not in the
accounting.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from multiagentg.application.command_gate import (
    Accion,
    Decision,
    decidir_herramienta,
)
from multiagentg.domain.imagegen import ImageGenPolicy, ImageGenPolicyError
from multiagentg.domain.risk import SecurityRisk
from multiagentg.infrastructure.web.imagegen import (
    TOOL_NAME,
    ImageAnswer,
    ImageBlocked,
    ImageGenOff,
    UnknownImageProvider,
    ask_of,
    provider_for,
    reason_if_off,
    run,
)
from multiagentg.infrastructure.web.imagegen import (
    recoger as recoger_trabajo,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

_REGISTRO = logging.getLogger("multiagentg.agent_server")

#: The section of `prefs.toml` (and of a project's `.mag/prefs.toml`) the knobs
#: live in, read from the file because the reader of the product does not
#: project it (see `politica_de_generacion`).
SECCION = "image_gen"


@dataclass(frozen=True, slots=True)
class Respuesta:
    """What the tool answers with: the text the agent reads, and whether it is
    an error —so a refusal, an off switch and a written image are told apart."""

    texto: str
    error: bool = False


class _Contabilidad:
    """The one accounting, handed over once at mount time.

    It is the SAME instance the `/v1` routes count with (`app.state.uso_v1`):
    the tool counts a generation in the only accumulator the product has, and
    without it a generation runs uncounted and says so, which is the honest
    answer for a mount that never wired it.
    """

    def __init__(self) -> None:
        self._uso = None

    def fijar(self, uso) -> None:
        self._uso = uso

    def actual(self):
        return self._uso


_CONTABILIDAD = _Contabilidad()


def fijar_contabilidad(uso) -> None:
    """Hand the tool the accounting the application already has (B-29)."""
    _CONTABILIDAD.fijar(uso)


def politica_de_generacion(cwd: str | None = None) -> ImageGenPolicy:
    """The policy in force for a working directory: state layer, then the project's.

    The section is read from the two files it lives in, the way the monthly
    budget reads `[presupuesto]` (B-34): `mag_api.leer_prefs` projects only the
    sections announced in `PREFS_DEFECTO`, so a section of `prefs.toml` that
    reader has never heard of would be silent, and an experimental surface
    nobody can turn on is not experimental, it is dead.

    A file that cannot be read, a section that is not a table, or a value that
    is not a knob leaves the DEFAULTS in force —the surface OFF, which is what
    an experimental one is before anyone turns it on— and says so in the log,
    the same side the caps of `media.image` and the budget fall to.
    """
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.agent_server.mag_api import CARPETA_MAG

    estado = _seccion_de(doctor.default_state_dir() / "prefs.toml")
    capa: dict[str, Any] = {}
    if cwd:
        capa = _seccion_de(Path(cwd) / CARPETA_MAG / "prefs.toml")
    try:
        # The project layer wins, per key, for the keys it names (P-120).
        return ImageGenPolicy.from_dict({**estado, **capa})
    except ImageGenPolicyError as exc:
        _REGISTRO.warning("image_gen invalid (%s): defaults in force", exc)
        return ImageGenPolicy()


def _seccion_de(ruta) -> dict[str, Any]:
    """The `image_gen` section of one file, or {} when it is not there.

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


def autorizar_generacion(ruta: str, cwd: str | None = None) -> Decision:
    """The gate decision over one generation, with the save path as its operand.

    It is the same decision the routes take (`decidir_herramienta` over the same
    context), with the identity a rule of `permisos.toml` names this tool by:
    `(image_gen, <save path>)`. A `deny` rule denies in every mode and a
    protected path (P-075) denies whatever the rules say; what the mode would
    ask for is asked where every other agent action is asked, and the tool
    honours that answer instead of opening a second confirmation.
    """
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    contexto = gate_ejecucion.current_context(cwd)
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=contexto,
        recurso=(TOOL_NAME, ruta),
        cwd=cwd,
    )


def generar(
    prompt: str,
    referencias: Sequence[str],
    ruta: str,
    *,
    fondo: bool = False,
    trabajo: str = "",
    cwd: str | None = None,
    conversacion: Any = None,
) -> Respuesta:
    """One generation under the policy in force, or why there is none.

    The order is the decision's order —policy, off, gate, provider, generation,
    cost— and a refusal at any step leaves nothing behind: no request, no file,
    no line in the accounting. With `fondo` the work continues in the
    background and the answer carries the job key it is collected with; with
    `trabajo` the call is that collection.
    """
    if trabajo.strip():
        return recoger(trabajo)
    politica = politica_de_generacion(cwd)
    apagada = _motivo_si_apagada(politica)
    if apagada:
        return Respuesta(apagada, error=True)
    decision = autorizar_generacion(ruta, cwd)
    if decision.accion is Accion.DENEGAR:
        return Respuesta(f"generación denegada: {decision.motivo}", error=True)
    try:
        proveedor = provider_for(politica)
    except UnknownImageProvider as exc:
        return Respuesta(str(exc), error=True)
    try:
        respuesta = run(
            prompt,
            ruta,
            politica,
            ask=ask_of(proveedor),
            provider=proveedor,
            references=referencias,
            ledger=_ledger(),
            cwd=cwd,
            background=fondo,
            avisar=_avisar(conversacion),
        )
    except (ImageGenOff, ImageBlocked, UnknownImageProvider, ValueError) as exc:
        return Respuesta(str(exc), error=True)
    return Respuesta(_texto(respuesta))


def recoger(clave: str) -> Respuesta:
    """The answer of a background job, or why that key is not one."""
    respuesta = recoger_trabajo(clave)
    if respuesta is None:
        return Respuesta(
            f"el trabajo {clave!r} no existe o ya salió de la memoria del proceso",
            error=True,
        )
    return Respuesta(_texto(respuesta))


def _motivo_si_apagada(politica: ImageGenPolicy) -> str:
    """Why the surface is off, with the knob to turn back on, or '' if it is on."""
    return reason_if_off(politica)


def _ledger():
    """The accounting port: one counted call per answered generation.

    With no accounting wired (a mount that never handed one over) the
    generation runs uncounted and the answer says it, instead of inventing a
    second accumulator.
    """
    uso = _CONTABILIDAD.actual()
    if uso is None:
        return None

    def contar(proveedor: str, dinero: float | None) -> None:
        uso.contar_consulta(TOOL_NAME, proveedor, dinero)

    return contar


def _avisar(conversacion: Any):
    """The completion notice of a background job, in the conversation's stream.

    It goes through `_on_event_with_state_lock` when the conversation has it
    —the vendored door for an event emitted from a thread that is not the run
    loop— and falls back to appending it to the event log. Without a
    conversation there is no notice, which is the case of every call that did
    not come from the agent.
    """
    if conversacion is None:
        return None

    def avisar(texto: str) -> None:
        # `importlib` and not a `from`: the vendor is not a dependency of the
        # lock —it is the tree under `vendor/`, which the static analyser is
        # told to exclude— and this module must load without it.
        import importlib

        message_event = importlib.import_module(
            "openhands.sdk.event.llm_convertible.message"
        ).MessageEvent
        sdk_llm = importlib.import_module("openhands.sdk.llm")

        aviso = message_event(
            source="environment",
            llm_message=sdk_llm.Message(
                role="user", content=[sdk_llm.TextContent(text=texto)]
            ),
        )
        con_cerrojo = getattr(conversacion, "_on_event_with_state_lock", None)
        if callable(con_cerrojo):
            con_cerrojo(aviso)
            return
        estado = getattr(conversacion, "state", None)
        append = getattr(estado, "append_event", None)
        if callable(append):
            append(aviso)

    return avisar


def _texto(respuesta: ImageAnswer) -> str:
    """The answer as the text the agent reads: file, provider, price and state."""
    cuerpo = respuesta.payload()
    return json.dumps(cuerpo, ensure_ascii=False, sort_keys=True)
