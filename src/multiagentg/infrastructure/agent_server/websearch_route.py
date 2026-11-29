"""The web search route's body: policy, gate, rate, provider and accounting (B-41).

Everything the search route needs, in one function, so the route itself stays a
call and no step of a search is decided anywhere else:

1. **the policy** is read from the product's own configuration —the `websearch`
   section of `prefs.toml`, in the state folder first and in a project's
   `.mag/prefs.toml` layer over it (P-120), the project winning key by key, with
   the reader `presupuesto.budget_in_force` already reads `[presupuesto]` with
   (`presupuesto.section_in_force`). There is no second configuration store for
   these knobs, exactly as there is none for `media.image`.
2. **the gate** decides: a web search is one more action, and its identity for a
   rule of `permisos.toml` is `websearch.use` with the query as its operand —the
   same `(tool, input)` mechanism the `read`/`edit` paths, the MCP identity
   (P-042) and our own `webfetch` (P-117) use. What the mode would ask for is
   asked through the ONE tray of pending confirmations (P-044), with its own
   origin, so the search is refused with 403 by a `deny` rule and asked for with
   409 otherwise —never executed without an answer.
3. **the rate** is the limiter the application already has
   (`app.state.limite_investigar`), adjusted to the policy's ceiling: one
   limiter, one window, one count.
4. **the provider** is the one the policy names, asked through the client the
   product already has, with the key from the protected store in the environment.
5. **the accounting** is `app.state.uso_v1`: one call per answered query, with
   the price the policy declares for one query or with none.

A search that is off, unknown, over its rate or denied does not leave the
machine and is not counted: what nobody was charged for is not in the accounting.
"""

import logging

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    Decision,
    decidir_herramienta,
)
from multiagentg.application.hooks import huella_de_operacion
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.websearch import WebsearchPolicy, WebsearchPolicyError
from multiagentg.infrastructure.web.search import SearchAnswer

#: The origin a pending search confirmation comes from, in the ONE tray (P-044).
ORIGEN_BUSQUEDA = "websearch"
#: The identity a rule of `permisos.toml` names a web search with (B-41).
ACCION_DE_BUSQUEDA = "websearch.use"
#: The name the accounting counts a search under, beside the profiles of `/v1`.
PERFIL_DE_BUSQUEDA = "websearch"
#: The section of `prefs.toml` (and of a project's `.mag/prefs.toml`) the knobs
#: live in: the four of `domain.websearch.WebsearchPolicy` name one key each.
SECCION_BUSQUEDA = "websearch"

_REGISTRO = logging.getLogger("multiagentg.agent_server")


def politica_de_busqueda(cwd: str | None = None) -> WebsearchPolicy:
    """The policy in force for a working directory: state layer, then the project's.

    A file that cannot be read, a section that is not a table, or a value that
    is not a knob leaves the DEFAULTS in force and says so in the log, because a
    policy that cannot be read is not a reason to stop searching —the same side
    the caps of `media.image` fall to. Writing goes through `mag_api`'s own
    validation, so this is only the read side of a rule the product has.

    The section is read from its two files with the reader `[presupuesto]` (B-34)
    uses, not through `mag_api.leer_prefs`: that reader projects only the
    sections `PREFS_DEFECTO` announces, and `websearch` is not one of them, so
    nothing the user writes in the file the product points him at would ever
    come back from it.
    """
    from multiagentg.infrastructure.agent_server import presupuesto

    try:
        return WebsearchPolicy.from_dict(
            presupuesto.section_in_force(SECCION_BUSQUEDA, cwd)
        )
    except WebsearchPolicyError as exc:
        _REGISTRO.warning("websearch invalid (%s): defaults in force", exc)
        return WebsearchPolicy()


def autorizar_busqueda(consulta: str, cwd: str | None = None) -> None:
    """Let the query through the gate, or refuse it without having asked anyone.

    `deny` —a rule of `permisos.toml`, the `plan` mode, a `pre_tool` hook in
    `deny`— answers 403. Anything the mode would ask for is asked through the
    same tray, with the same single use and the same five minutes as every other
    confirmation: the client that gets the 409 confirms it with
    `POST /api/confirmaciones/<id>` and repeats the SAME request.
    """
    from multiagentg.infrastructure.agent_server import gate_ejecucion

    contexto = gate_ejecucion.leer_contexto(cwd)
    decision = decidir_herramienta(
        solo_lectura=False,
        riesgo=SecurityRisk.MEDIUM,
        contexto=contexto,
        recurso=(ACCION_DE_BUSQUEDA, consulta),
        cwd=cwd,
    )
    if decision.accion is Accion.PERMITIR:
        return
    detalle = _detalle(decision, contexto, consulta)
    if decision.accion is Accion.DENEGAR:
        raise gate_ejecucion.EjecucionNoAutorizada(
            403, {"error": "busqueda_denegada", **detalle}
        )
    bandeja = gate_ejecucion.CONFIRMACIONES
    huella = huella_de_operacion(
        ORIGEN_BUSQUEDA,
        {"operacion": ACCION_DE_BUSQUEDA, "consulta": consulta, "cwd": cwd or ""},
    )
    if bandeja.consumir_operacion(huella):
        return
    clave = bandeja.pedir_operacion(
        huella,
        origen=ORIGEN_BUSQUEDA,
        etiqueta=ACCION_DE_BUSQUEDA,
        contexto=cwd or "",
        detalle=detalle,
    )
    raise gate_ejecucion.EjecucionNoAutorizada(
        409,
        {
            "error": "requiere_confirmacion",
            "confirmacion": clave,
            "origen": ORIGEN_BUSQUEDA,
            "huella": huella,
            **detalle,
            "confirmar": {"metodo": "POST", "ruta": f"/api/confirmaciones/{clave}"},
        },
    )


def _detalle(
    decision: Decision, contexto: ContextoDePuerta, consulta: str
) -> dict[str, object]:
    """What the refusal says about the query, in the shape the tray shows."""
    return {
        "operacion": ACCION_DE_BUSQUEDA,
        "consulta": consulta,
        "riesgo": decision.riesgo.value,
        "modo": {"agente": contexto.agente.value, "permiso": contexto.permiso.value},
        "motivo": decision.motivo,
    }


def buscar(
    consulta: str,
    estado,
    cwd: str | None = None,
) -> SearchAnswer:
    """One query under the policy in force: results, provider and its price.

    `estado` is the application state the route has (`limite_investigar` for the
    rate and `uso_v1` for the accounting). What it raises is what the route
    already answers: `SearchOff` (the search is off), `UnknownProvider`,
    `SearchBlocked` (the provider's address, P-117), the 429 of the limiter and
    the 403/409 of the gate.

    The order is the decision's order —policy, off, gate, provider, rate,
    query, cost— and a query refused at any step leaves nothing behind: no
    request, no socket, no line in the accounting.
    """
    from multiagentg.infrastructure.agent_server.limite_frecuencia import (
        ajustar_a_la_politica,
        exigir_cupo,
    )
    from multiagentg.infrastructure.web.providers import ask_of
    from multiagentg.infrastructure.web.search import (
        SearchOff,
        provider_for,
        reason_if_off,
        run,
    )

    texto = (consulta or "").strip()
    if not texto:
        raise ValueError("consulta vacía")
    politica = politica_de_busqueda(cwd)
    apagada = reason_if_off(politica)
    if apagada:
        raise SearchOff(apagada)
    autorizar_busqueda(texto, cwd)
    proveedor = provider_for(politica)
    limite = getattr(estado, "limite_investigar", None)
    uso = getattr(estado, "uso_v1", None)
    return run(
        texto,
        politica,
        ask=ask_of(proveedor),
        provider=proveedor,
        limiter=None
        if limite is None
        else lambda: exigir_cupo(ajustar_a_la_politica(limite, politica)),
        ledger=None
        if uso is None
        else lambda modelo, dinero: uso.contar_consulta(
            PERFIL_DE_BUSQUEDA, modelo, dinero
        ),
    )
