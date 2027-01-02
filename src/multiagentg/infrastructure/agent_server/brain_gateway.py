"""The one brain execution pipeline behind /v1 and /brain/v1 (spec 039).

Layer: infrastructure (it runs where the own server routes run).

What it does, in the order the product already did it for /v1/chat/completions:
the session header is validated (before any profile is loaded), the profiles
are read, the pre_message hook is asked, the profile is resolved, its key is
checked, the month budget and the call cap are applied, the router is called
in the LLM thread pool, and the ONE answered call is accounted. A protocol
adapter (`harness_protocols.py`) only translates its wire format before and
after this pipeline: hooks, failover, budgets, accounting, routed headers and
safe errors happen here exactly once per call.

The /v1 chat route delegates here too. It is the same pipeline, not a second
implementation: the legacy answer mapping stays in the route because it is
the legacy contract.
"""

import asyncio
import functools
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from fastapi import HTTPException, Request

from multiagentg.application.brain_routing.router import (
    BrainRouter,
    HookDenegado,
    HookPideConfirmacion,
    RouterResult,
    UnknownProfileError,
)
from multiagentg.application.brain_routing.transport import (
    ProfileOverlay,
    RequestOptions,
    TransportFailure,
)
from multiagentg.domain.brain import BrainProfile, price_of
from multiagentg.domain.clave_api import ClaveApi
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.agent_server import callers
from multiagentg.infrastructure.agent_server.harness_protocols import (
    InvalidSessionId,
    session_from_headers,
)

#: Threads for the LLM calls, apart from asyncio's default pool. That pool is
#: `min(32, cpu + 4)` threads shared by the vault, git or diagnostics; one LLM
#: call lasts up to `timeout_s` (300 s by default). Measured 2026-09-30 with 4
#: CPUs (8 threads): 8 simultaneous 2 s chats took 2.05 s and 9 took 4.03 s;
#: while they were busy, the rest of the blocking routes waited behind them
#: (P-057). Here only other chats wait.
HILOS_LLM = 16
_ejecutor_llm: ThreadPoolExecutor | None = None
_ejecutor_llm_cerrojo = threading.Lock()


def in_llm_thread(funcion, *args, **kwargs):
    """Runs `funcion` in the LLM pool and returns its future."""
    global _ejecutor_llm
    with _ejecutor_llm_cerrojo:
        if _ejecutor_llm is None:
            _ejecutor_llm = ThreadPoolExecutor(
                max_workers=HILOS_LLM, thread_name_prefix="mag-llm"
            )
        ejecutor = _ejecutor_llm
    bucle = asyncio.get_running_loop()
    return bucle.run_in_executor(ejecutor, functools.partial(funcion, *args, **kwargs))


@dataclass(frozen=True, slots=True)
class BrainRequest:
    """One translated brain call, as a protocol adapter hands it over.

    `messages` and `tools` already speak the internal OpenAI-shaped model;
    `options` is what the protocol asked to change about this call (generation
    values), never what the session header says: that one is read from the
    request itself and merged in by the pipeline.
    """

    messages: list[dict[str, object]]
    model: str | None = None
    tools: list[dict[str, object]] | None = None
    options: RequestOptions | None = None


@dataclass(frozen=True, slots=True)
class BrainAnswer:
    """One answered call: the router result and the headers it publishes.

    `routed_via` carries `X-Routed-Via` and, only when the failover dropped a
    band, `X-Band-Drop` (PC-03): the routing decision the product already
    publishes in the answer, not in a log.
    """

    result: RouterResult
    routed_via: dict[str, str]


class BrainGateway:
    """The pipeline, its one accounting and the models it serves.

    One instance per app: it owns the `UsoV1` the whole server counts with
    (the agent's tools receive the same instance), so there is no second
    accumulator and the monthly budget is decided on the same numbers the
    `/api/uso/v1` surface shows.
    """

    def __init__(self, app, token, db_path=None, workspace_path=None):
        from multiagentg.infrastructure.agent_server.uso_v1 import (
            UsoV1,
            tope_del_entorno,
        )

        self.app = app
        self.token = token
        self.db_path = db_path
        self.workspace_path = workspace_path
        # The usage history lives beside mag.db when there is one (parity
        # row 99): totals survive a restart, the per-process caps do not.
        ruta_uso = None
        if db_path is not None:
            from pathlib import Path

            ruta_uso = Path(db_path).parent / "uso.db"
        self.uso = UsoV1(tope_del_entorno(), ruta=ruta_uso)
        app.state.uso_v1 = self.uso
        # The key resolver /v1 uses is published for whoever cannot import this
        # component: the warming (B-16) lives in `automatizaciones`, and R5 of
        # the layers rule forbids the cycle (`agent_server` imports
        # `automatizaciones` to mount the service).
        app.state.resolver_clave_de_perfil = self.resolver_clave

    def resolver_clave(self, perfil: BrainProfile) -> str | None:
        """The key of `perfil` from the environment or the vault."""
        from multiagentg.infrastructure.agent_server.mag_api import (
            resolver_clave_con_boveda,
        )

        return resolver_clave_con_boveda(self.app.state, perfil)

    def cargar_perfiles(self):
        """The profile store, or the 500 the route always answered."""
        from multiagentg.infrastructure.brain_profiles.profiles import (
            BrainProfilesError,
            load_brain_profiles,
        )

        try:
            return load_brain_profiles()
        except BrainProfilesError as e:
            raise HTTPException(status_code=500, detail=str(e)) from e

    def modelos(self, *, context_window: bool = False) -> dict[str, object]:
        """The OpenAI model list; `context_window` only when declared.

        The legacy /v1/models list never sets `context_window`: its contract is
        unchanged (R1). The /brain/v1 list adds it, per profile, only when
        `BrainProfile.contexto_tokens` declares it -- never inferred.
        """
        store = self.cargar_perfiles()
        datos: list[dict[str, object]] = []
        for name, profile in store.profiles.items():
            entrada: dict[str, object] = {
                "id": name,
                "object": "model",
                "owned_by": profile.kind,
            }
            if context_window and profile.contexto_tokens is not None:
                entrada["context_window"] = profile.contexto_tokens
            datos.append(entrada)
        return {"object": "list", "data": datos}

    def _router(self, store) -> BrainRouter:
        """The router of this call, with the app's health and rankings."""
        from multiagentg.infrastructure.agent_server import gate_ejecucion
        from multiagentg.infrastructure.agent_server.mag_api import TomlHookGate
        from multiagentg.infrastructure.brain_profiles.litellm_transport import (
            LiteLLMTransport,
        )

        salud = None
        rankings = None
        if self.db_path is not None:
            from multiagentg.infrastructure.store.rankings_sqlite import RankingsSqlite
            from multiagentg.infrastructure.store.salud_sqlite import SaludSqlite

            salud = SaludSqlite(self.db_path)
            # P-065: the band in force comes from what `mag bench` measured;
            # without the database the router keeps the one in brains.toml.
            rankings = RankingsSqlite(self.db_path)
        return BrainRouter(
            store,
            LiteLLMTransport(),
            key_resolver=self.resolver_clave,
            hook_gate=TomlHookGate(),
            salud=salud,
            confirmaciones=gate_ejecucion.CONFIRMACIONES,
            rankings=rankings,
        )

    def session(self, request: Request) -> str | None:
        """The selected harness session, or the safe 400 of an invalid one.

        It is the one place the header contract becomes an HTTP answer, so a
        route that must validate the session before translating its body calls
        it first and the pipeline reads the same value again.
        """
        try:
            return session_from_headers(request.headers)
        except InvalidSessionId as e:
            # Before any profile is loaded or any brain is called: the header
            # is affinity metadata, and a malformed one is the caller's error.
            raise HTTPException(status_code=400, detail=str(e)) from e

    async def ejecutar(
        self, request: Request, entrada: BrainRequest, *, harness: bool = False
    ) -> BrainAnswer:
        """One brain call through the whole pipeline, accounted exactly once.

        `harness` says whether this call comes from a /brain/v1 protocol. Only
        there the native session headers are read and become ephemeral affinity
        metadata; the legacy /v1 request is untouched by them, exactly as it
        was before the harness contract existed.
        """
        from multiagentg.infrastructure.agent_server import (
            presupuesto as presupuesto_v1,
        )
        from multiagentg.infrastructure.agent_server.mag_api import MagApiError

        sesion = self.session(request) if harness else None
        opciones = _con_sesion(entrada.options, sesion)
        store = self.cargar_perfiles()
        router = self._router(store)
        # P-043: the message hook goes before the profile. Its 403/409 cannot
        # come out after the 404 of an unknown model or the 500 of a missing
        # key: the message is not sent to any brain.
        try:
            router.comprobar_pre_message(entrada.messages, model=entrada.model)
        except MagApiError as e:
            # hooks.toml unreadable: without reading the gate nothing passes.
            raise HTTPException(status_code=500, detail=str(e)) from e
        except (HookDenegado, HookPideConfirmacion) as e:
            raise hook_response(e) from e
        try:
            profile = router.resolve(entrada.model)
        except UnknownProfileError as e:
            raise _perfil_desconocido(e, entrada.model, harness) from e
        if profile.api_key_env and not self.resolver_clave(profile):
            raise HTTPException(
                status_code=500,
                detail=(
                    "falta la clave del perfil "
                    + repr(profile.name)
                    + ": la variable "
                    + profile.api_key_env
                    + " no está definida"
                ),
            )
        # The monthly money budget is checked before the call cap (B-34): it
        # is the limit that tolerates nothing, and an exhausted level cuts
        # with the usual 429 and its Retry-After until the 1st of the month.
        ahora = datetime.now(UTC)
        # A subagent's call spends its own agent's budget, not that of the
        # agent in force, and any agent's carries its own `request` overlay:
        # the ticket the call holds says whose it is.
        caller = callers.holder(request.headers.get(callers.TICKET_HEADER))
        opciones = _con_superposicion(opciones, caller, profile.name)
        ambitos = presupuesto_v1.scopes(
            workspace=self.workspace_path,
            agent=caller.agent if caller is not None and caller.child else "",
        )
        presupuesto_en_vigor = presupuesto_v1.budget_in_force()
        # B-35: a permissioned key's money is its own and its cap is the one
        # the key declares. The `user` identity becomes the key name, and the
        # key's monthly budget replaces `monthly_user` when it declares one.
        # It is NOT another account: the same `UsoV1`, the same call and lock.
        clave = getattr(request.state, "clave", None)
        if isinstance(clave, ClaveApi):
            ambitos = replace(ambitos, user=clave.nombre)
            if clave.dinero_declarado():
                presupuesto_en_vigor = replace(
                    presupuesto_en_vigor, monthly_user=clave.monthly_usd
                )
        self.uso.exigir_presupuesto(ambitos, presupuesto_en_vigor, ahora)
        self.uso.exigir_cupo(profile.name)
        try:
            result = await in_llm_thread(
                router.chat,
                entrada.messages,
                model=entrada.model,
                tools=entrada.tools,
                pre_message_comprobado=True,
                options=opciones,
            )
        except UnknownProfileError as e:
            raise _perfil_desconocido(e, entrada.model, harness) from e
        except (HookDenegado, HookPideConfirmacion) as e:
            # A hook of the user stopped it: no brain received the message, so
            # it is not a profile failure (502).
            raise hook_response(e) from e
        except MagApiError as e:
            raise HTTPException(status_code=500, detail=str(e)) from e
        except TransportFailure as e:
            raise _fallo_de_transporte(e, router, profile) from e
        # Answered: counted in the profile that answered -- after a failover
        # hop that is not the one requested (P-053) -- with what the provider
        # counted for the call (P-115). Money comes from the price THAT
        # profile declares for THAT model; without one there are tokens only.
        respondio = router.last_profile or profile
        self.uso.contar(
            result.profile_name,
            result.responded_model,
            result.usage,
            price_of(respondio, result.responded_model),
            ambitos=ambitos,
            ahora=ahora,
        )
        routed_via = {"X-Routed-Via": f"{profile.name}/{result.responded_model}"}
        if result.band_drop:
            # PC-03: the plan asks to warn "in the session, not in a log", and
            # in /v1 the session is the HTTP answer.
            routed_via["X-Band-Drop"] = f"{result.from_band}->{result.to_band}"
        return BrainAnswer(result=result, routed_via=routed_via)


def _perfil_desconocido(
    error: UnknownProfileError, model: str | None, harness: bool
) -> HTTPException:
    """The 404 of a model that names no profile.

    A harness gets no unbounded value of its own back; the legacy /v1 answer is
    the one of always.
    """
    detalle = str(error)
    if harness and model is not None and len(model) > 128:
        detalle = "el model pedido no nombra ningún perfil"
    return HTTPException(status_code=404, detail=detalle)


def _con_sesion(
    options: RequestOptions | None, sesion: str | None
) -> RequestOptions | None:
    """The request options with the selected session merged in, or None.

    None (and no session) keeps the legacy call: the transport is not even
    given the argument. A session without other options still creates one,
    because affinity is itself an option.
    """
    if sesion is None:
        return options
    return replace(options or RequestOptions(), session_id=sesion)


def _con_superposicion(
    options: RequestOptions | None, caller: callers.Caller | None, profile: str
) -> RequestOptions | None:
    """The options with the overlay of the agent that calls, for this profile only.

    An overlay may carry a credential of the provider the agent names. A failover
    answers from another one, which must not receive it.
    """
    if caller is None or caller.overlay.vacio():
        return options
    overlay = ProfileOverlay(profile, caller.overlay.headers, caller.overlay.body)
    return replace(options or RequestOptions(), overlay=overlay)


def _fallo_de_transporte(
    error: TransportFailure, router: BrainRouter, profile: BrainProfile
) -> HTTPException:
    """The safe 400/502 of a failed call, without the provider's text.

    The upstream text can carry secrets (keys, tokens) and the client does
    not need it: the profile and the cause are enough. After a hop, the one
    that failed last is not the initial one: the router leaves it in
    `last_profile` during the loop.
    """
    failed = router.last_profile or profile
    if error.kind is FailureKind.INVALID_REQUEST:
        # P-080: an invalid request (400, 422, a model that does not exist, a
        # vetoed content) is the caller's fault, not the brain's: 400, not
        # 502. The router does not hop on this failure either (NO_SALTAN).
        return HTTPException(
            status_code=400,
            detail=(
                f"el perfil {failed.name!r} rechazó la petición "
                f"({error.kind}): revisa el model, los mensajes y los parámetros"
            ),
        )
    return HTTPException(
        status_code=502,
        detail=f"el perfil {failed.name!r} no respondió ({error.kind})",
    )


def hook_response(error):
    """The 403 or 409 a message hook answers with when it stops (P-043).

    No brain received the message, so it is not a profile failure. The 409 of
    `pre_message` in `ask` carries a confirmation with its id and its route,
    the same machinery as the bash route: once the operation is approved, the
    repeated request passes.
    """
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        CONFIRMACIONES,
        ORIGEN_CEREBRO,
        EjecucionNoAutorizada,
    )

    if isinstance(error, HookPideConfirmacion):
        clave = CONFIRMACIONES.pedir_operacion(
            error.operacion,
            etiqueta=error.hook,
            detalle={"hook": error.hook, "motivo": str(error)},
        )
        return EjecucionNoAutorizada(
            409,
            {
                "error": "requiere_confirmacion",
                "hook": error.hook,
                "confirmacion": clave,
                "origen": ORIGEN_CEREBRO,
                "huella": error.operacion,
                "motivo": str(error),
                "confirmar": {"metodo": "POST", "ruta": f"/api/confirmaciones/{clave}"},
            },
        )
    return HTTPException(
        status_code=403,
        detail=f"{error}: el mensaje no se envió a ningún cerebro",
    )


def tool_calls_v1(tool_calls) -> list[dict[str, object]]:
    """The native calls in the OpenAI API shape (P-066).

    The transport delivers `ToolCall(id, name, arguments)`; the /v1 client
    expects `{"id", "type": "function", "function": {"name", "arguments"}}`,
    with the arguments still as text. No calls gives an empty list.
    """
    return [
        {
            "id": llamada.id,
            "type": "function",
            "function": {"name": llamada.name, "arguments": llamada.arguments},
        }
        for llamada in tool_calls
    ]
