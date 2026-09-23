"""Puerto de transporte LLM + router por perfiles con failover por bandas."""

from dataclasses import dataclass

from multiagentg.application.brain_routing.transport import TransportFailure
from multiagentg.application.ladder.failover import (
    HopPolicy,
    Ladder,
    TurnPhase,
)
from multiagentg.application.ladder.ranking import Band, ModelRanking


class UnknownProfileError(LookupError):
    """El model pedido no nombra ningún perfil: 404 con la lista, no adivinanza."""


@dataclass(frozen=True, slots=True)
class RouterResult:
    text: str
    responded_model: str
    profile_name: str
    hopped: bool


class BrainRouter:
    """Elige perfil por model/defecto y vuelca al siguiente de la banda si falla.

    Cada petición HTTP es un turno nuevo (stateless): turn_phase siempre
    BEFORE_ANY. El router se crea por petición con un Ladder fresco: el
    failover agota hasta 3 intentos dentro de la petición; la memoria de
    salud entre peticiones queda fuera de esta v1 (explícito, no olvido).
    """

    def __init__(self, store, transport, ladder=None):
        self.store = store
        self.transport = transport
        if ladder is None:
            ladder = Ladder(
                rankings=[
                    ModelRanking(
                        model_ref=p.name,
                        band=Band(p.band),
                        source="manual",
                    )
                    for p in store.profiles.values()
                ],
                health={},
                hop_policy=HopPolicy.TURN_BOUNDARY,
                max_attempts_per_request=3,
            )
        self.ladder = ladder

    def resolve(self, model):
        name = model if model else self.store.default_profile
        try:
            return self.store.profiles[name]
        except KeyError as e:
            known = sorted(self.store.profiles)
            raise UnknownProfileError(
                f"perfil {name!r} desconocido; hay: {known}"
            ) from e

    def chat(self, messages, model=None):
        profile = self.resolve(model)
        attempt, hopped, failed_ref = 1, False, profile.name
        while True:
            try:
                chunks = list(self.transport.complete(profile, messages, None))
                text = "".join(c.text for c in chunks)
                return RouterResult(text, profile.model, profile.name, hopped)
            except TransportFailure as e:
                decision = self.ladder.next_model_after_failure(
                    failed_ref, e.kind, TurnPhase.BEFORE_ANY, attempt
                )
                if not decision.should_hop or decision.next_model is None:
                    raise
                hopped = True
                failed_ref = profile.name
                profile = self.store.profiles[decision.next_model]
                attempt += 1
