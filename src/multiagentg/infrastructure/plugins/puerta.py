"""The gate: what a declared plugin may run, and with which effect (P-122).

The gate governs, which means it answers one question per hook: *does the
manifest declare this plugin, and does it declare this point of the turn for
it?* If the answer is no, the hook does not run and the refusal says why. If it
is yes, the effect is the one `application.hooks.sentido_de_hook` already
decides for that point in that mode —never a decision taken here. Running
the hook's command goes through the execution gate of the product, given by
whoever runs the hook: `gate_ejecucion.autorizar_comando` with `ORIGEN_HOOK`,
the very call `gate_superficies.py:153` already makes for a command hook.
Two consequences worth stating:

- a hook never gets more than the manifest declares: the declaration is a
  closed list, and a point outside it is refused;
- there is no second hook semantics. `pre_tool` in `allow` lets it pass, `deny`
  stops it, `ask` asks for confirmation; in a *posterior* point (`post_tool`,
  `post_message`) `ask` does not ask and `deny` does not authorize, because the
  action already happened. That is P-043, read from the same function the rest
  of the product reads it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from multiagentg.application.hooks import Efecto, Sentido, sentido_de_hook
from multiagentg.infrastructure.plugins.cargador import HookCargado, PluginCargado
from multiagentg.infrastructure.plugins.config import Topes
from multiagentg.infrastructure.plugins.manifiesto import PluginDeclarado

#: The points of the turn each vendored event belongs to. The four are the ones
#: `application.hooks.HOOKS` already has; the other two events of the SDK
#: (`SessionStart`, `SessionEnd`) belong to the lifetime of a session, not to a
#: turn, so they have no point here and a hook on them is refused rather than
#: mapped to something that only looks similar.
EVENTO_A_PUNTO = {
    "pre_tool_use": "pre_tool",
    "post_tool_use": "post_tool",
    "user_prompt_submit": "pre_message",
    "stop": "post_message",
}

#: The only hook type that runs. A `prompt` or `agent` hook needs a model to
#: evaluate it, and the manifest declares no model: nothing here invents one.
TIPOS_EJECUTABLES = frozenset({"command"})


class Veredicto(StrEnum):
    """What the gate answered about one hook of one plugin."""

    ADMITIDO = "admitido"
    RECHAZADO = "rechazado"


@dataclass(frozen=True, slots=True)
class Decision:
    """The answer for one hook, with the reason and the effect it would have.

    `punto` is empty when the refusal is about the plugin as a whole (it is not
    declared, or the name does not match), because then there is no hook to
    name. `sentido` is only filled for an admitted hook: it is what the decision
    to run it looks like under `sentido_de_hook`, and a refused hook has none.
    """

    plugin: str
    punto: str
    veredicto: Veredicto
    motivo: str
    sentido: Sentido | None = None


@dataclass(frozen=True, slots=True)
class HookEjecutado:
    """What happened when a hook was run, or why it was not."""

    ejecutado: bool
    exito: bool = False
    motivo: str = ""
    salida: str = ""
    decision: str = ""


def sentido_declarado(declaracion: PluginDeclarado, punto: str) -> Sentido:
    """The effect of `punto` under its declared mode.

    The mode comes from the plugin's declaration and the effect from
    `sentido_de_hook`, so an undeclared point —which never reaches here— is not
    a special case: this function is only called with a declared one.
    """
    modo = declaracion.modo(punto)
    if modo is None:  # pragma: no cover — the gate refuses it before calling
        raise ValueError(f"el hook {punto} no está declarado para {declaracion.name}")
    return sentido_de_hook(punto, modo)


def _rechazo(plugin: str, punto: str, motivo: str) -> Decision:
    return Decision(
        plugin=plugin, punto=punto, veredicto=Veredicto.RECHAZADO, motivo=motivo
    )


def verificar_hook(declaracion: PluginDeclarado, hook: HookCargado) -> Decision:
    """What the gate says about one hook the plugin exposes."""
    punto = EVENTO_A_PUNTO.get(hook.evento)
    if punto is None:
        return _rechazo(
            declaracion.name,
            "",
            f"el evento {hook.evento} no es ninguno de los cuatro puntos del "
            "turno (pre_tool, post_tool, pre_message, post_message)",
        )
    modo = declaracion.modo(punto)
    if modo is None:
        return _rechazo(
            declaracion.name,
            punto,
            f"el hook {punto} no está declarado en plugins.toml para "
            f"{declaracion.name}",
        )
    return Decision(
        plugin=declaracion.name,
        punto=punto,
        veredicto=Veredicto.ADMITIDO,
        motivo=f"el hook {punto} está declarado en {modo}",
        sentido=sentido_de_hook(punto, modo),
    )


def verificar_plugin(
    declaracion: PluginDeclarado,
    cargado: PluginCargado,
    topes: Topes | None = None,
) -> tuple[Decision, ...]:
    """Every hook of `cargado`, decided against `declaracion`.

    The name is checked first: a plugin whose manifest says another name than
    the one declared is refused as a whole, because the declaration names the
    plugin and not a folder. Then one decision per hook, in the order the points
    of the turn are read, with the cap of `topes.hooks_por_plugin` refusing the
    ones that do not fit.
    """
    if cargado.name != declaracion.name:
        return (
            _rechazo(
                declaracion.name,
                "",
                f"el plugin se llama {cargado.name!r}, no {declaracion.name!r} "
                "como está declarado",
            ),
        )
    maximo = topes.hooks_por_plugin if topes is not None else None
    orden = {punto: pos for pos, punto in enumerate(EVENTO_A_PUNTO.values())}
    decisiones: list[Decision] = []
    for hook in sorted(
        cargado.hooks, key=lambda h: orden.get(EVENTO_A_PUNTO.get(h.evento, ""), 99)
    ):
        decision = verificar_hook(declaracion, hook)
        if (
            decision.veredicto is Veredicto.ADMITIDO
            and maximo is not None
            and sum(1 for d in decisiones if d.veredicto is Veredicto.ADMITIDO)
            >= maximo
        ):
            decision = _rechazo(
                declaracion.name,
                decision.punto,
                f"el plugin ya expone {maximo} hooks, que es el tope "
                f"(MAG_PLUGINS_HOOKS_POR_PLUGIN)",
            )
        decisiones.append(decision)
    return tuple(decisiones)


def _evento(hook: HookCargado) -> object:
    """The vendored event object for this hook's point of the turn."""
    from multiagentg.infrastructure.plugins.cargador import _modulo

    modulo = _modulo("openhands.sdk.hooks")
    nombres = {
        "pre_tool_use": "PRE_TOOL_USE",
        "post_tool_use": "POST_TOOL_USE",
        "user_prompt_submit": "USER_PROMPT_SUBMIT",
        "stop": "STOP",
    }
    tipo = getattr(modulo.HookEventType, nombres.get(hook.evento, "STOP"))
    return modulo.HookEvent(event_type=tipo)


def ejecutar_hook(
    decision: Decision,
    hook: HookCargado,
    cwd: str = "",
    autorizar: Callable[[str, str], None] | None = None,
) -> HookEjecutado:
    """Run the hook behind the gate, or say why not.

    The order matters: the decision, then the effect it has under the semantics
    that already exist, then the execution gate, and only then the command. A
    hook that is refused never reaches the third step; a hook whose effect is
    stopping does not either, because there is nothing to approve —the action
    already happened (P-043).

    `autorizar` is the execution gate of the product —
    `gate_ejecucion.autorizar_comando`, the one every command surface goes
    through, called as `autorizar(comando, cwd)` and refusing by raising— given
    by whoever runs the hook: this package hangs from `agent_server`, so
    importing the gate from there would close a cycle between components (R5
    of `mag capas`). With no gate declared a hook does not run: nothing here
    invents a second execution gate.
    """
    if decision.veredicto is Veredicto.RECHAZADO:
        return HookEjecutado(ejecutado=False, motivo=decision.motivo)
    if hook.tipo not in TIPOS_EJECUTABLES:
        return HookEjecutado(
            ejecutado=False,
            motivo=(
                f"el hook es de tipo {hook.tipo!r} y el manifiesto no declara "
                "un modelo con el que evaluarlo: solo corren los de tipo command"
            ),
        )
    sentido = decision.sentido
    if sentido is not None and sentido.efecto is Efecto.DETENER:
        return HookEjecutado(ejecutado=False, motivo=sentido.motivo)
    if not hook.comando:
        return HookEjecutado(
            ejecutado=False, motivo="el hook no tiene comando que ejecutar"
        )
    if autorizar is None:
        return HookEjecutado(
            ejecutado=False,
            motivo=(
                "no hay una puerta de ejecución declarada: el comando del hook no corre"
            ),
        )
    try:
        autorizar(hook.comando, cwd)
    except Exception as e:
        return HookEjecutado(
            ejecutado=False,
            motivo=f"el comando del hook no pasó la puerta de ejecución: {e}",
        )
    from multiagentg.infrastructure.plugins.cargador import _modulo

    ejecutor = _modulo("openhands.sdk.hooks.executor").HookExecutor(working_dir=cwd)
    resultado = ejecutor.execute(hook.definicion, _evento(hook))
    return HookEjecutado(
        ejecutado=True,
        exito=bool(getattr(resultado, "success", False)),
        motivo=str(getattr(resultado, "error", "") or ""),
        salida=str(getattr(resultado, "stdout", "") or ""),
        decision=str(getattr(getattr(resultado, "decision", None), "value", "") or ""),
    )
