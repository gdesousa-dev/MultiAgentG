"""Dato puro de perfiles de cerebro (domain: sin I/O, sin imports de capas)."""

import re
from dataclasses import dataclass

PROFILE_NAME = re.compile(r"[a-z0-9_-]{1,32}")
BRAIN_KINDS = ("local", "openai_compatible")
MODEL_STATUS = ("active", "beta", "deprecated")

# The transports a model can declare. `http` is the call the product has always
# made --LiteLLM, `openai/<modelo>` against `base_url`--; `websocket` is the
# same chat over a websocket to the same `base_url`, with the scheme swapped
# (http->ws, https->wss). The transport is chosen per model, and choosing
# does not touch the failover: the router keeps one transport and the ladder
# keeps its order, whatever each profile declares (B-40).
TRANSPORTE_HTTP = "http"
TRANSPORTE_WEBSOCKET = "websocket"
TRANSPORTES = (TRANSPORTE_HTTP, TRANSPORTE_WEBSOCKET)

# The marker between the model and the variant the user writes
# (`<modelo>#<variante>`, B-40). It is not part of any model id: a declared
# model id carrying it is refused, so `#` only ever means "the variant that
# follows".
MARCA_VARIANTE = "#"
#: A variant name is what the user types after the marker: short, and without
#: the marker itself.
VARIANT_NAME = re.compile(r"[a-z0-9_-]{1,32}")


class VarianteDesconocida(ValueError):
    """The request named a variant the model does not declare."""


@dataclass(frozen=True, slots=True)
class ModelVariant:
    """A variant a model declares, and what it resolves to (B-40).

    `name` is what the user writes after `#`; `suffix` is what that name
    appends to the base model id to form the id the provider receives. The
    declaration carries the suffix and not the resolved id on purpose: the
    same variant name can sit on several base ids, and what a provider calls
    a variant today is a string the profile owns, not a rule the product
    infers from a model name.
    """

    name: str
    suffix: str


# Límites por defecto de cada llamada al cerebro (P-033). Sin ellos litellm
# espera hasta 6000 s y no acota la salida. Se cambian por perfil en
# brains.toml (`timeout_s`, `max_tokens`).
#
# - timeout_s: segundos que se espera la respuesta de UNA llamada. 300 s da
#   margen a un modelo local que carga en frío y genera despacio; el cliente
#   HTTP puede reintentar hasta 2 veces por su cuenta, así que el peor caso por
#   perfil ronda 3 veces este valor.
# - max_tokens: tope de tokens generados por llamada (defecto conservador: si
#   un modelo de razonamiento queda corto, se sube en su perfil).
TIMEOUT_S_DEFECTO = 300.0
MAX_TOKENS_DEFECTO = 4096

# Ventana de contexto más pequeña que el servidor vendido acepta para el LLM
# del agente: su LLM rechaza una menor salvo que el proceso arranque con
# ALLOW_SHORT_CONTEXT_WINDOWS (medido en su validador).mag no declara una
# ventana por defecto porque no la conoce: un perfil que no la declara se
# queda como hasta ahora, y uno que la declara por debajo de este suelo es un
# error de configuración, no un perfil válido.
CONTEXTO_MINIMO = 16384


@dataclass(frozen=True, slots=True)
class Price:
    """The price a profile declares for one of its models, per million tokens.

    Money is only shown with a price someone wrote down: there is no price
    table in this repo and none is inferred from a model name, because a name
    says nothing about what a provider charges for it today. So a profile
    without a declared price counts tokens and says that it has no price,
    rather than showing a number nobody measured.
    """

    input_per_million: float
    output_per_million: float


@dataclass(frozen=True, slots=True)
class BrainModel:
    id: str
    enabled: bool
    status: str
    origen: str
    #: El precio declarado de este modelo, o None si el perfil no lo declara.
    #: Solo con él se puede hablar de dinero (P-115).
    price: Price | None = None
    #: The variants this model declares, by the name the user writes after `#`
    #: (B-40). Empty when it declares none: a request that writes a variant
    #: then does not resolve, instead of resolving to a guess.
    variants: tuple[ModelVariant, ...] = ()
    #: The transport this model is called over (B-40): `http` (the one of
    #: always) or `websocket`. `http` when it declares none.
    transport: str = TRANSPORTE_HTTP
    #: How long this model's provider cache lives, in seconds, when the profile
    #: declares it (B-40). None when it does not: a cache nobody measured gets
    #: no lifetime invented for it, as with a price.
    cache_ttl_s: float | None = None
    #: Explicit provider reasoning effort. None leaves resolution to the profile
    #: kind; no provider-specific value list is imposed here (P-103).
    reasoning_effort: str | None = None


@dataclass(frozen=True, slots=True)
class BrainProfile:
    name: str
    kind: str
    base_url: str
    model: str
    band: str
    api_key_env: str
    models: tuple[BrainModel, ...] = ()
    timeout_s: float = TIMEOUT_S_DEFECTO
    max_tokens: int = MAX_TOKENS_DEFECTO
    #: Ventana de contexto del cerebro, en tokens de entrada, cuando se conoce.
    #: No es `max_tokens` (ese es el tope de salida): es lo que el agente puede
    #: mandar sin salirse de la ventana, y es lo que el condensador de
    #: contexto del servidor vendido necesita para resumir a tiempo (P-119).
    contexto_tokens: int | None = None
    #: El precio declarado del perfil, para el perfil de un solo modelo (el de
    #: `model = "..."` sin bloque `models`). Con bloque `models` el precio es
    #: de cada modelo: uno solo para todos sería un número inventado (P-115).
    price: Price | None = None
    #: The same three declarations for the single-model profile (the one of
    #: `model = "..."` without a `models` block, B-40). With a `models` block
    #: they are read from each model: one value for all of them would be a
    #: statement nobody wrote, as with the price.
    variants: tuple[ModelVariant, ...] = ()
    transport: str = TRANSPORTE_HTTP
    cache_ttl_s: float | None = None
    #: Single-model reasoning override. A models block reads each entry instead,
    #: so this value is never an undocumented default across that block (P-103).
    reasoning_effort: str | None = None


def price_of(perfil: BrainProfile, modelo: str) -> Price | None:
    """El precio declarado de `modelo` dentro de `perfil`, o None si no hay.

    El precio es del modelo, no del perfil: un perfil con varios modelos a
    precios distintos no puede heredar uno solo. Sin bloque `models` el perfil
    declara el de su modelo único, que es el que contestará.
    """
    for entrada in perfil.models:
        if entrada.id == modelo:
            return entrada.price
    if not perfil.models and modelo == perfil.model:
        return perfil.price
    return None


def modelos_activos(perfil: BrainProfile) -> list[str]:
    """Ids usables: el modelo único legacy o los enabled del bloque models."""
    if not perfil.models:
        return [perfil.model]
    return [m.id for m in perfil.models if m.enabled]


def variants_of(perfil: BrainProfile, modelo: str) -> tuple[ModelVariant, ...]:
    """The variants `modelo` declares inside `perfil`, or none (B-40).

    The variant is of the model, not of the profile: a profile with several
    models at different variants cannot inherit one list. Without a `models`
    block the profile declares those of its single model, which is the one
    that will answer.
    """
    for entrada in perfil.models:
        if entrada.id == modelo:
            return entrada.variants
    if not perfil.models and modelo == perfil.model:
        return perfil.variants
    return ()


def _modelo_declarado(perfil: BrainProfile, modelo: str) -> BrainModel | None:
    """Find one source among exact ids and declared variant results."""
    candidatos = [
        entrada
        for entrada in perfil.models
        if entrada.id == modelo
        or any(modelo == entrada.id + variante.suffix for variante in entrada.variants)
    ]
    return candidatos[0] if len(candidatos) == 1 else None


def transport_of(perfil: BrainProfile, modelo: str) -> str:
    """The transport `modelo` is called over (B-40): `http` unless declared.

    Same shape as `variants_of`: per model with a `models` block, the
    profile's own one for the single-model profile, and `http` --the call of
    always-- when nothing is declared. A resolved variant id keeps its source
    transport only when exactly one declaration can produce that id (P-103).
    """
    entrada = _modelo_declarado(perfil, modelo)
    if entrada is not None:
        return entrada.transport
    if not perfil.models and modelo == perfil.model:
        return perfil.transport
    return TRANSPORTE_HTTP


def cache_ttl_of(perfil: BrainProfile, modelo: str) -> float | None:
    """How long `modelo`'s provider cache lives, in seconds, if declared.

    None when nobody declared it: a lifetime is not inferred from a model
    name, exactly as a price is not (B-40).
    """
    for entrada in perfil.models:
        if entrada.id == modelo:
            return entrada.cache_ttl_s
    if not perfil.models and modelo == perfil.model:
        return perfil.cache_ttl_s
    return None


def reasoning_effort_of(perfil: BrainProfile, modelo: str) -> str | None:
    """Resolve the declared reasoning effort for `modelo` (P-103).

    A model entry wins inside a models block; the profile value applies only to
    the single-model form. A unique resolved variant id keeps its declaration;
    an ambiguous one guesses nothing. Without an explicit value, local brains
    disable reasoning and other kinds omit the field. No capability is inferred
    from a model name.
    """
    declarado = None
    entrada = _modelo_declarado(perfil, modelo)
    if entrada is not None:
        declarado = entrada.reasoning_effort
    elif not perfil.models and modelo == perfil.model:
        declarado = perfil.reasoning_effort
    if declarado is not None:
        return declarado
    return "none" if perfil.kind == "local" else None


def cache_a_punto_de_caducar(
    ttl_s: float,
    *,
    ultimo_contacto_s: float,
    ahora_s: float,
    anticipacion_s: float = 0.0,
) -> bool:
    """Whether the cache of a model is about to expire, or has already (B-40).

    The arithmetic is the warming loop's (B-16, `warming.py`): the keep-alive
    goes out `anticipacion_s` BEFORE `ttl_s` since the last contact, never
    after --late, the first real call pays the cold start anyway--. The
    instants arrive from outside, measured with the same clock that loop
    uses: this function decides with them, it does not keep a second one.

    `ttl_s` is the one declared for the model (`cache.ttl_s`), and a model
    that declares none is not warmed by this path: its window is the one the
    service configures as a whole, which is where it lived before B-40.
    """
    return ahora_s + anticipacion_s >= ultimo_contacto_s + ttl_s


def partir_variante(modelo: str) -> tuple[str, str | None]:
    """(`<base>`, `<variante>` o None) of the model as requested (B-40).

    The variant rides after `#` and is not part of the base id. A request
    without the marker carries no variant; a marker with nothing after it
    carries none either, and the base goes as written.
    """
    base, marca, variante = modelo.partition(MARCA_VARIANTE)
    if not marca:
        return modelo, None
    variante = variante.strip()
    return base, variante or None


def resolver_variante(modelo: str, variantes: tuple[ModelVariant, ...]) -> str:
    """The model id the provider receives: base + the declared suffix (B-40).

    Without a declared variant the request is the base id as written, which is
    the behaviour of always. A variant name the model does not declare is a
    `VarianteDesconocida`: resolving it to a guess would send a model nobody
    asked for.
    """
    base, nombre = partir_variante(modelo)
    if nombre is None:
        return base
    for entrada in variantes:
        if entrada.name == nombre:
            return base + entrada.suffix
    nombres = ", ".join(entrada.name for entrada in variantes)
    raise VarianteDesconocida(
        f"variant {nombre!r} is not declared by {base!r} "
        f"(declared: {nombres or 'none'})"
    )
