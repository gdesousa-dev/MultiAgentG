"""Puerto de transporte LLM + router por perfiles con failover por bandas."""

from collections.abc import Callable
from dataclasses import dataclass

from multiagentg.application.brain_routing.hooks import HookGate
from multiagentg.application.brain_routing.transport import (
    ToolCall,
    TransportFailure,
)
from multiagentg.application.ladder.failover import (
    HopPolicy,
    Ladder,
    TurnPhase,
)
from multiagentg.application.ladder.health import (
    ProviderHealth,
    failure_to_health_update,
)
from multiagentg.application.ladder.ranking import Band, ModelRanking
from multiagentg.domain.brain import BrainProfile, modelos_activos
from multiagentg.domain.failures import FailureKind


class UnknownProfileError(LookupError):
    """El model pedido no nombra ningún perfil: 404 con la lista, no adivinanza."""


class HookDenegado(TransportFailure):
    """Un hook del usuario frenó el mensaje antes de llegar a ningún cerebro.

    Sigue siendo un TransportFailure de clase PERMISSION (quien ya captura el
    fallo de transporte no cambia), pero quien quiera distinguirlo de un 403 del
    proveedor puede: aquí nadie contestó porque nadie recibió nada.
    """

    def __init__(self, hook: str) -> None:
        super().__init__(FailureKind.PERMISSION, f"hook {hook} en deny")
        self.hook = hook


@dataclass(frozen=True, slots=True)
class RouterResult:
    text: str
    responded_model: str
    profile_name: str
    hopped: bool
    # El failover por bandas ya decide si el salto bajó de banda (PC-03); sin
    # estos campos esa decisión se quedaba en la escalera y el plan §6.3 pedía
    # avisar "en la sesión, no en un log". `band_drop` es la bandera de la
    # decisión; las bandas son las que la decisión publicó, o None si no hubo
    # salto.
    band_drop: bool = False
    from_band: Band | None = None
    to_band: Band | None = None
    #: Las llamadas a herramienta nativas de la respuesta (P-066). Vacío si el
    #: modelo contestó con texto, que es lo de siempre.
    tool_calls: tuple[ToolCall, ...] = ()


class BrainRouter:
    """Elige perfil por model/defecto y vuelca al siguiente de la banda si falla.

    Cada petición HTTP es un turno nuevo (stateless): turn_phase siempre
    BEFORE_ANY. El router se crea por petición con un Ladder fresco: el
    failover agota hasta 3 intentos dentro de la petición; la memoria de
    salud entre peticiones queda fuera de esta v1 (explícito, no olvido).
    """

    def __init__(
        self,
        store,
        transport,
        ladder=None,
        key_resolver=None,
        hook_gate=None,
        salud=None,
    ):
        self.store = store
        self.transport = transport
        self._key_resolver: Callable[[BrainProfile], str | None] | None = key_resolver
        self._hook_gate: HookGate | None = hook_gate
        self._salud = salud
        self.last_profile: BrainProfile | None = None
        if ladder is None:
            salud_previa = dict(salud.cargar()) if salud is not None else {}
            ladder = Ladder(
                rankings=[
                    ModelRanking(
                        model_ref=p.name,
                        band=Band(p.band),
                        source="manual",
                    )
                    for p in store.profiles.values()
                    if modelos_activos(p)
                ],
                health=salud_previa,
                hop_policy=HopPolicy.TURN_BOUNDARY,
                max_attempts_per_request=3,
            )
        self.ladder = ladder

    def resolve(self, model):
        name = model if model else self.store.default_profile
        try:
            perfil = self.store.profiles[name]
        except KeyError as e:
            known = sorted(self.store.profiles)
            raise UnknownProfileError(
                f"perfil {name!r} desconocido; hay: {known}"
            ) from e
        if not modelos_activos(perfil):
            raise UnknownProfileError(f"perfil {name!r} sin modelos activos")
        return perfil

    def chat(self, messages, model=None, *, tools=None):
        """Un turno del modelo. `tools` son las herramientas que puede llamar."""
        if (
            self._hook_gate is not None
            and self._hook_gate.modo("pre_message") == "deny"
        ):
            raise HookDenegado("pre_message")
        profile = self.resolve(model)
        attempt, hopped = 1, False
        band_drop, from_band, to_band = False, None, None
        while True:
            self.last_profile = profile
            try:
                if self._key_resolver is None:
                    api_key = None
                else:
                    api_key = self._key_resolver(profile)
                chunks = list(
                    self.transport.complete(profile, messages, api_key, tools=tools)
                )
                text = "".join(c.text for c in chunks)
                llamadas = tuple(tc for c in chunks for tc in c.tool_calls)
                return RouterResult(
                    text,
                    profile.model,
                    profile.name,
                    hopped,
                    band_drop=band_drop,
                    from_band=from_band,
                    to_band=to_band,
                    tool_calls=llamadas,
                )
            except TransportFailure as e:
                self._anotar_fallo(profile, e)
                decision = self.ladder.next_model_after_failure(
                    profile.name, e.kind, TurnPhase.BEFORE_ANY, attempt
                )
                if not decision.should_hop or decision.next_model is None:
                    raise
                hopped = True
                # La bajada de banda del último salto: es la que explica por
                # qué contesta este perfil y no el que se pidió.
                band_drop = decision.is_band_drop
                from_band, to_band = decision.from_band, decision.to_band
                profile = self.store.profiles[decision.next_model]
                attempt += 1

    def _anotar_fallo(self, profile, error: TransportFailure) -> None:
        """Registra el fallo en el ledger del turno y lo persiste si hay store."""
        previo = self.ladder.health.get(
            profile.name,
            ProviderHealth(provider_id=profile.name, model_id=profile.model),
        )
        actual = failure_to_health_update(
            previo,
            error.kind,
            retry_after_ms=error.retry_after_ms,
            error_message=error.message,
        )
        self.ladder.health[profile.name] = actual
        if self._salud is not None:
            import contextlib

            with contextlib.suppress(Exception):
                self._salud.guardar(actual)
