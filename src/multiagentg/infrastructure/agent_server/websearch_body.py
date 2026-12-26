"""The body the agent's web search tool calls: policy, gate, rate and accounting (B-41).

Layer: infrastructure (it lives with the mount of the vendored server). It
loads without the vendor, like `imagegen_body`: the tool module is the one that
imports the SDK, and everything a search DECIDES is here.

Everything a search needs, in one place, so the tool registration stays a call
and no step of a search is decided anywhere else:

1. **the query** is trimmed first, and an empty one is refused before anything
   else: no policy is read, no rule is asked, no provider is resolved, no rate
   window is spent and nothing is counted.
2. **the policy** is the product's own `[websearch]` section, read per call from
   the state layer and the project's `.mag/` layer over it (P-120), with the
   reader the route already uses (`websearch_route.politica_de_busqueda`): one
   meaning per knob in every place that applies it.
3. **the gate** decides only the DENY half: the decision is
   `application.command_gate.decidir_herramienta` over the identity a rule of
   `permisos.toml` names the search with (`websearch.use`, B-41) and the query
   as its operand. What the mode would ASK for is not asked here: an agent
   action is already asked, once, by the execution gate the product installs on
   `Agent._requires_user_confirmation` (`gate_ejecucion`), and a tool cannot
   open a second confirmation nobody would answer.
4. **the provider and the destination** are the pipeline's
   (`infrastructure/web/search.py`): the closed provider registry, and the same
   rule `webfetch` applies to an address (P-117).
5. **the rate** is the limiter the application already has
   (`app.state.limite_investigar`), re-aimed at `max_per_minute`: one limiter,
   one window, one count. Past it the answer is an error observation with the
   existing `Retry-After`, and the provider is not called.
6. **the accounting** is `app.state.uso_v1`, the one `/v1` counts with: one call
   per answered query, with the declared price or with none. The limiter and the
   accounting are handed over once, at mount time: no second instance is ever
   created here.

A search that is off, denied, unknown, blocked or over its rate does not leave
the machine and is not counted: what nobody was charged for is not in the
accounting. The provider's key is read only through `key_of(provider)`, from the
environment name its `secret_name` declares; it never travels in an answer, a
log or a preference file, and a provider exception is redacted before it
becomes an observation.
"""

import json
from dataclasses import dataclass

from fastapi import HTTPException

from multiagentg.application.command_gate import Accion, decidir_herramienta
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.websearch import SearchProvider
from multiagentg.infrastructure.agent_server.websearch_route import (
    ACCION_DE_BUSQUEDA,
    PERFIL_DE_BUSQUEDA,
    politica_de_busqueda,
)
from multiagentg.infrastructure.web.search import (
    SearchAnswer,
    UnknownProvider,
    key_of,
    provider_for,
    reason_if_off,
    run,
)

#: The name the agent calls the tool by.
TOOL_NAME = "websearch"

#: The identity a rule of `permisos.toml` names the tool's action with: the
#: route's own, so a rule cannot mean two things in the two surfaces.
ACCION = ACCION_DE_BUSQUEDA


@dataclass(frozen=True, slots=True)
class Respuesta:
    """What the tool answers with: the text the agent reads, and whether it is
    an error, so a refusal and a searched query are told apart."""

    texto: str
    error: bool = False


class _Servicios:
    """The one limiter and the one accounting, handed over once at mount time.

    They are the SAME instances the application already has
    (`app.state.limite_investigar`, `app.state.uso_v1`): a search is counted in
    the only accumulator the product has and cuts against the only window, and
    without them it runs uncounted and uncapped, which is the honest answer for
    a mount that never wired them.
    """

    def __init__(self) -> None:
        self._limite = None
        self._uso = None

    def fijar_limite(self, limite) -> None:
        self._limite = limite

    def fijar_contabilidad(self, uso) -> None:
        self._uso = uso

    def limite(self):
        return self._limite

    def contabilidad(self):
        return self._uso


_SERVICIOS = _Servicios()


def fijar_limite(limite) -> None:
    """Hand the tool the rate limiter the application already has (B-41)."""
    _SERVICIOS.fijar_limite(limite)


def fijar_contabilidad(uso) -> None:
    """Hand the tool the accounting the application already has (B-41)."""
    _SERVICIOS.fijar_contabilidad(uso)


def buscar(consulta: str, cwd: str | None = None) -> Respuesta:
    """One search through the agent tool, or why there is none.

    The order is the decision's order —query, policy, off, provider,
    destination, rate, request, cost— and a search refused at any step leaves
    nothing behind: no request, no socket, no line in the accounting.
    """
    texto = (consulta or "").strip()
    if not texto:
        return Respuesta("consulta vacía", error=True)
    politica = politica_de_busqueda(cwd)
    apagada = reason_if_off(politica)
    if apagada:
        return Respuesta(apagada, error=True)
    decision = _decidir(texto, cwd)
    if decision.accion is Accion.DENEGAR:
        return Respuesta(f"búsqueda denegada: {decision.motivo}", error=True)
    try:
        proveedor = provider_for(politica)
    except UnknownProvider as exc:
        return Respuesta(str(exc), error=True)
    try:
        respuesta = run(
            texto,
            politica,
            ask=_preguntar(proveedor),
            provider=proveedor,
            limiter=_limite(politica),
            ledger=_contabilidad(),
        )
    except HTTPException as exc:
        return Respuesta(_texto_del_429(exc), error=True)
    except Exception as exc:
        # Any provider exception: the key it might carry is taken out first.
        return Respuesta(_sin_clave(str(exc), proveedor), error=True)
    return Respuesta(_texto(respuesta))


def _decidir(consulta: str, cwd: str | None):
    """The DENY half of the gate over `(websearch.use, query)`.

    It is the same decision the route takes (`decidir_herramienta` over the same
    context), with the identity a rule of `permisos.toml` names the search by.
    What the mode would ASK for is not asked here: the vendor's execution gate
    asks it, once, before the action runs.
    """
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    contexto = gate_ejecucion.current_context(cwd)
    return decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=contexto,
        recurso=(ACCION_DE_BUSQUEDA, consulta),
        cwd=cwd,
    )


def _preguntar(proveedor):
    """The client of the provider, from the one registry the product has."""
    from multiagentg.infrastructure.web.providers import ask_of

    return ask_of(proveedor)


def _limite(politica):
    """The shared limiter, re-aimed at the policy, as the route consumes it."""
    from multiagentg.infrastructure.agent_server.limite_frecuencia import (
        ajustar_a_la_politica,
        exigir_cupo,
    )

    limite = _SERVICIOS.limite()
    if limite is None:
        return None
    return lambda: exigir_cupo(ajustar_a_la_politica(limite, politica))


def _contabilidad():
    """The accounting port over the one instance the application mounts."""
    uso = _SERVICIOS.contabilidad()
    if uso is None:
        return None
    return lambda proveedor, dinero: uso.contar_consulta(
        PERFIL_DE_BUSQUEDA, proveedor, dinero
    )


def _texto(respuesta: SearchAnswer) -> str:
    """The answer as the agent reads it, with whether it reached the accounting.

    An answer with a summary keeps the order of its body, so the agent reads the
    summary before the links; the others keep the sorted text they always had.
    """
    cuerpo = {**respuesta.payload(), "contado": respuesta.counted}
    return json.dumps(cuerpo, ensure_ascii=False, sort_keys=respuesta.summary is None)


def _texto_del_429(exc: HTTPException) -> str:
    """The limiter's refusal with the Retry-After the route already gives."""
    cabeceras = exc.headers or {}
    return f"{exc.detail}\nRetry-After: {cabeceras.get('Retry-After', '')}"


def _sin_clave(texto: str, proveedor: SearchProvider) -> str:
    """The provider's message with its key taken out, when it carries one.

    The key is read from the environment name the provider declares
    (`key_of`), which is the only place it lives: a provider that answers with
    it inside its own error is redacted before the agent reads the observation,
    and nothing here writes it anywhere.
    """
    clave = key_of(proveedor)
    if clave and clave in texto:
        return texto.replace(clave, "[redacted]")
    return texto
