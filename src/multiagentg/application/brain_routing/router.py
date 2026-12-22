"""Puerto de transporte LLM + router por perfiles con failover por bandas."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from multiagentg.application.brain_routing.hooks import HookGate
from multiagentg.application.brain_routing.transport import (
    ToolCall,
    TransportFailure,
    Usage,
)
from multiagentg.application.hooks import (
    Efecto,
    huella_de_operacion,
    sentido_de_hook,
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
from multiagentg.application.ladder.ranking import Band
from multiagentg.application.ladder.vigencia import (
    RankingsStore,
    rankings_de_perfiles,
)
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


class HookPideConfirmacion(TransportFailure):
    """Un hook del usuario está en `ask` y la operación no está aprobada.

    No es un fallo del cerebro: nadie recibió nada. Lleva la huella de la
    operación para que quien contesta (la ruta HTTP, o el CLI) sepa qué hay que
    confirmar, y el mensaje se envía solo cuando la aprobación de ESA operación
    esté vigente.
    """

    def __init__(self, hook: str, operacion: str, motivo: str = "") -> None:
        super().__init__(FailureKind.PERMISSION, motivo or f"hook {hook} en ask")
        self.hook = hook
        self.operacion = operacion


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
    #: Lo que el proveedor contó de esta llamada (P-115), o None si no contó
    #: nada. Viaja tal cual llegó: ni se suma ni se completa con ceros.
    usage: Usage | None = None
    #: La razón con la que el proveedor cerró la respuesta (spec 039), o None
    #: si no la dijo. Los adaptadores de protocolo la mapean a su vocabulario;
    #: el Chat de siempre la ignora y sigue sintetizando su `stop`/`tool_calls`.
    finish_reason: str | None = None


#: El prefijo con que un cliente LiteLLM nombra al perfil que apunta a este
#: servidor (`openai/<perfil>`). El agente llega así, y el router tiene que
#: quitarlo o el nombre no resuelve ningún cerebro.
PREFIJO_LITELLM = "openai/"


def partir_modelo(model: str | None) -> tuple[str | None, str | None]:
    """(`<perfil>`, `<modelo>` o None) del nombre con el que se pide un cerebro.

    Acepta las tres formas que llegan a `/v1`: el perfil solo (`uno`), con el
    prefijo del cliente (`openai/uno`, lo que manda el agente) y con el modelo
    elegido dentro del perfil (`openai/uno/llama3.2:3b`). Nada (o espacios)
    significa «el perfil predeterminado».
    """
    crudo = (model or "").strip()
    if not crudo:
        return None, None
    nombre = crudo.removeprefix(PREFIJO_LITELLM)
    perfil, _, modelo = nombre.partition("/")
    return perfil, (modelo or None)


class BrainRouter:
    """Elige perfil por model/defecto y vuelca al siguiente de la banda si falla.

    Cada petición HTTP es un turno nuevo (stateless): turn_phase siempre
    BEFORE_ANY. El router se crea por petición con un Ladder fresco: el
    failover agota hasta 3 intentos dentro de la petición; la memoria de
    salud entre peticiones queda fuera de esta v1 (explícito, no olvido).

    La banda de cada perfil sale de `rankings_de_perfiles` (P-065): la medición
    que `mag bench` registró en `model_rankings`, si es de este modelo y no ha
    caducado; si no, la que declara `brains.toml`, que nunca se sobreescribe en
    silencio. `mag ladder` enseña esa misma decisión.
    """

    def __init__(
        self,
        store,
        transport,
        ladder=None,
        key_resolver=None,
        hook_gate=None,
        salud=None,
        confirmaciones=None,
        rankings: RankingsStore | None = None,
    ):
        self.store = store
        self.transport = transport
        self._key_resolver: Callable[[BrainProfile], str | None] | None = key_resolver
        self._hook_gate: HookGate | None = hook_gate
        self._salud = salud
        #: Las confirmaciones de `pre_message` en `ask`. Sin ellas —la CLI, una
        #: corrida— `ask` es un freno: no hay a quién preguntar, y dejar pasar
        #: sería dar por buena una autorización que nadie dio.
        self._confirmaciones = confirmaciones
        self.last_profile: BrainProfile | None = None
        if ladder is None:
            salud_previa = dict(salud.cargar()) if salud is not None else {}
            mediciones = list(rankings.cargar()) if rankings is not None else []
            ladder = Ladder(
                rankings=rankings_de_perfiles(store.profiles, mediciones),
                health=salud_previa,
                hop_policy=HopPolicy.TURN_BOUNDARY,
                max_attempts_per_request=3,
            )
        self.ladder = ladder

    def resolve(self, model):
        name, _model = partir_modelo(model)
        if name is None:
            name = self.store.default_profile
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

    def _modo_de_hook(self, hook: str) -> str:
        return self._hook_gate.modo(hook) if self._hook_gate is not None else "allow"

    def comprobar_pre_message(self, messages, model=None) -> None:
        """El hook `pre_message` sobre estos mensajes, antes de tocar un cerebro.

        Devuelve `None` si el mensaje puede salir. Si no, lanza sin haber
        enviado nada: `HookDenegado` (403) cuando el hook está en `deny`, o
        `HookPideConfirmacion` (409 con su decisión) cuando está en `ask` y la
        operación no está aprobada. La aprobación se gasta aquí y vale para esa
        operación una sola vez.
        """
        sentido = sentido_de_hook("pre_message", self._modo_de_hook("pre_message"))
        if sentido.efecto is Efecto.PERMITIR:
            return
        if sentido.efecto is Efecto.DETENER:
            raise HookDenegado("pre_message")
        operacion = huella_de_operacion(
            "pre_message", messages, model or self.store.default_profile
        )
        if self._confirmaciones is not None and self._confirmaciones.consumir_operacion(
            operacion
        ):
            return
        raise HookPideConfirmacion("pre_message", operacion, sentido.motivo)

    def chat(
        self,
        messages,
        model=None,
        *,
        tools=None,
        pre_message_comprobado=False,
        options=None,
    ):
        """Un turno del modelo. `tools` son las herramientas que puede llamar.

        `options` son los valores opcionales de esta petición (spec 039): se
        pasan al transporte en cada intento, y sin ellos la llamada es la de
        siempre -- ni siquiera se manda el argumento, para que un transporte
        que no lo conoce siga funcionando.
        """
        if not pre_message_comprobado:
            # El hook manda antes que el perfil: su 403/409 no sale después del
            # 404 de un modelo desconocido ni del 500 de una clave que falta.
            self.comprobar_pre_message(messages, model)
        profile = self.resolve(model)
        _nombre, modelo = partir_modelo(model)
        if modelo is not None:
            profile = replace(profile, model=modelo)
        attempt, hopped = 1, False
        band_drop, from_band, to_band = False, None, None
        while True:
            self.last_profile = profile
            try:
                if self._key_resolver is None:
                    api_key = None
                else:
                    api_key = self._key_resolver(profile)
                if options is None:
                    respuesta = self.transport.complete(
                        profile, messages, api_key, tools=tools
                    )
                else:
                    respuesta = self.transport.complete(
                        profile, messages, api_key, tools=tools, options=options
                    )
                chunks = respuesta.chunks
                uso = respuesta.usage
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
                    usage=uso,
                    finish_reason=respuesta.finish_reason,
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
