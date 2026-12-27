"""Brain profiles loaded from ``brains.toml`` in the state dir.

Kinds ``local`` and ``openai_compatible`` map onto an OpenAI-compatible
HTTP API (Ollama exposes one at ``/v1``). ``kind = "arena"`` is rejected
until an Arena API exists. API keys resolve only from the environment,
never from disk.

Each profile may set ``timeout_s`` (seconds to wait for one call),
``max_tokens`` (cap on generated tokens), ``contexto_tokens`` (the brain's
input context window, which the vendored agent server needs to condense a long
conversation in time, P-119) and a ``[profiles.price]`` table with the price
per million tokens that the `/v1` accounting needs to show money (P-115); the
defaults are in ``multiagentg.domain.brain``. A price is never inferred: a
profile without one counts tokens and says it has no price.

Since B-40 the same declaration names, per profile and per model, the
``variants`` the user can request (``modelo#variante`` resolves to the base
plus the declared suffix), the ``transport`` the model is called over
(``http``, the one of always, or ``websocket``) and the ``cache`` table with
``ttl_s`` --how long that model's provider cache lives, in seconds. All three
are read exactly where the price is: on the model of a ``models`` block, and
on the profile when it has a single model. None of the three changes the
ladder or the meaning of a band.

``reasoning_effort`` follows that same single-model/per-model declaration rule
(P-103). A local profile defaults to ``none`` when it has no explicit value;
other kinds omit the option. Non-blank provider strings pass through unchanged.
"""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from multiagentg.application.ladder.ranking import Band
from multiagentg.domain.brain import (
    BRAIN_KINDS,
    CONTEXTO_MINIMO,
    MARCA_VARIANTE,
    MAX_TOKENS_DEFECTO,
    MODEL_STATUS,
    PROFILE_NAME,
    TIMEOUT_S_DEFECTO,
    TRANSPORTE_HTTP,
    TRANSPORTES,
    VARIANT_NAME,
    BrainModel,
    BrainProfile,
    ModelVariant,
    Price,
)
from multiagentg.infrastructure import doctor

BRAINS_FILENAME = "brains.toml"


class BrainProfilesError(ValueError):
    """Invalid brain profiles configuration."""


@dataclass(frozen=True, slots=True)
class BrainProfileStore:
    profiles: dict[str, BrainProfile]
    default_profile: str


def load_brain_profiles(state_dir: Path | None = None) -> BrainProfileStore:
    base = state_dir if state_dir is not None else doctor.default_state_dir()
    path = base / BRAINS_FILENAME
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise BrainProfilesError(f"no se puede leer {path}: {exc}") from exc
    try:
        data = tomllib.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise BrainProfilesError(f"{path} no es TOML válido: {exc}") from exc
    default_name = data.get("default_profile", "")
    entries = data.get("profiles", [])
    if not default_name or not isinstance(entries, list) or not entries:
        raise BrainProfilesError(
            f"{path} debe declarar default_profile y al menos un [[profiles]]"
        )
    profiles: dict[str, BrainProfile] = {}
    for entry in entries:
        profile = _parse_profile(entry)
        if profile.name in profiles:
            raise BrainProfilesError(f"perfil duplicado: {profile.name!r}")
        profiles[profile.name] = profile
    if default_name not in profiles:
        raise BrainProfilesError(
            f"default_profile {default_name!r} no está en [[profiles]]"
        )
    return BrainProfileStore(profiles=profiles, default_profile=default_name)


def _parse_profile(entry: object) -> BrainProfile:
    if not isinstance(entry, dict):
        raise BrainProfilesError("cada [[profiles]] debe ser una tabla TOML")
    name = entry.get("name", "")
    kind = entry.get("kind", "")
    if not name or not isinstance(name, str):
        raise BrainProfilesError("cada perfil necesita un name no vacío")
    if PROFILE_NAME.fullmatch(name) is None:
        raise BrainProfilesError(
            f"perfil {name!r}: name no válido (a-z, 0-9, _ o -, máx 32)"
        )
    if kind == "arena":
        raise BrainProfilesError("kind arena reservado hasta API Arena")
    if kind not in BRAIN_KINDS:
        raise BrainProfilesError(
            f"perfil {name!r}: kind {kind!r} no válido "
            f"(esperado uno de {', '.join(BRAIN_KINDS)})"
        )
    band_raw = entry.get("band", "")
    try:
        Band(str(band_raw))
    except ValueError as exc:
        raise BrainProfilesError(f"banda inválida en {name!r}") from exc
    base_url = entry.get("base_url", "")
    model = entry.get("model", "")
    api_key_env = entry.get("api_key_env", "")
    for field_name, value in (
        ("base_url", base_url),
        ("model", model),
        ("api_key_env", api_key_env),
    ):
        if not isinstance(value, str):
            raise BrainProfilesError(f"perfil {name!r}: {field_name} debe ser texto")
    if MARCA_VARIANTE in model:
        # La variante se pide al usar el modelo (`modelo#variante`), no se
        # declara dentro del id: un id con la marca sería ambiguo al resolver.
        raise BrainProfilesError(
            f"perfil {name!r}: el model {model!r} no puede llevar "
            f"{MARCA_VARIANTE!r}; la variante se pide al usar el modelo"
        )
    return BrainProfile(
        name=name,
        kind=kind,
        base_url=base_url,
        model=model,
        band=str(band_raw),
        api_key_env=api_key_env,
        models=_parse_models(name, entry.get("models", [])),
        timeout_s=_parse_timeout(name, entry.get("timeout_s", TIMEOUT_S_DEFECTO)),
        max_tokens=_parse_max_tokens(name, entry.get("max_tokens", MAX_TOKENS_DEFECTO)),
        contexto_tokens=_parse_contexto(name, entry.get("contexto_tokens")),
        price=_parse_price(name, entry.get("price")),
        variants=_parse_variantes(name, entry.get("variants")),
        transport=_parse_transporte(name, entry.get("transport", TRANSPORTE_HTTP)),
        cache_ttl_s=_parse_cache_ttl(name, entry.get("cache")),
        reasoning_effort=_parse_reasoning_effort(name, entry.get("reasoning_effort")),
    )


def _parse_transporte(perfil: str, raw: object) -> str:
    """El transporte declarado, o `http` si el perfil no declara ninguno.

    `http` es la llamada de siempre; `websocket` habla el mismo chat por un
    websocket contra el mismo `base_url`. Un valor que no es uno de los dos es
    un error de configuración, no un transporte adivinado (B-40).
    """
    if not isinstance(raw, str) or raw not in TRANSPORTES:
        raise BrainProfilesError(
            f"perfil {perfil!r}: transport {raw!r} no válido "
            f"(esperado uno de {', '.join(TRANSPORTES)})"
        )
    return raw


def _parse_variantes(perfil: str, raw: object) -> tuple[ModelVariant, ...]:
    """Las variantes declaradas como tabla `{ nombre = "sufijo" }`, o ninguna.

    El nombre es lo que el usuario escribe tras `#`; el sufijo es lo que ese
    nombre añade al id base. Se declaran los dos y ninguno se inventa: un
    nombre corto sin el sufijo no resuelve ningún modelo, y un sufijo con la
    marca dentro haría ambiguo el partido (B-40).
    """
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise BrainProfilesError(
            f'perfil {perfil!r}: variants debe ser una tabla {{ nombre = "sufijo" }}'
        )
    variantes: list[ModelVariant] = []
    for nombre, sufijo in raw.items():
        if not isinstance(nombre, str) or VARIANT_NAME.fullmatch(nombre) is None:
            raise BrainProfilesError(
                f"perfil {perfil!r}: nombre de variante {nombre!r} no válido "
                "(a-z, 0-9, _ o -, máx 32)"
            )
        if not isinstance(sufijo, str) or not sufijo:
            raise BrainProfilesError(
                f"perfil {perfil!r}: el sufijo de la variante {nombre!r} debe "
                "ser texto no vacío"
            )
        if MARCA_VARIANTE in sufijo:
            raise BrainProfilesError(
                f"perfil {perfil!r}: el sufijo de la variante {nombre!r} no "
                f"puede llevar {MARCA_VARIANTE!r}"
            )
        variantes.append(ModelVariant(name=nombre, suffix=sufijo))
    return tuple(sorted(variantes, key=lambda variante: variante.name))


def _parse_cache_ttl(perfil: str, raw: object) -> float | None:
    """La vida de la caché declarada en `[profiles.cache]`, o None si no está.

    Se declara en segundos y por encima de cero, como `timeout_s`: un cero
    sería una caché que no existe. Sin declaración no hay vida de caché: no se
    infiere de un nombre de modelo, igual que un precio (B-40).
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BrainProfilesError(
            f"perfil {perfil!r}: cache debe ser una tabla [profiles.cache] con ttl_s"
        )
    ttl = raw.get("ttl_s")
    if isinstance(ttl, bool) or not isinstance(ttl, int | float) or ttl <= 0:
        raise BrainProfilesError(
            f"perfil {perfil!r}: cache.ttl_s debe ser un número de segundos mayor que 0"
        )
    return float(ttl)


def _parse_reasoning_effort(perfil: str, raw: object) -> str | None:
    """Return an explicit provider string unchanged, or refuse a blank one."""
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise BrainProfilesError(
            f"perfil {perfil!r}: reasoning_effort debe ser texto no vacío"
        )
    return raw


def _parse_timeout(perfil: str, raw: object) -> float:
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw <= 0:
        raise BrainProfilesError(
            f"perfil {perfil!r}: timeout_s debe ser un número de segundos mayor que 0"
        )
    return float(raw)


def _parse_max_tokens(perfil: str, raw: object) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise BrainProfilesError(
            f"perfil {perfil!r}: max_tokens debe ser un entero mayor que 0"
        )
    return raw


def _parse_contexto(perfil: str, raw: object) -> int | None:
    """La ventana de contexto declarada, o None si el perfil no la declara.

    Un declarada por debajo de `CONTEXTO_MINIMO` es un error con su motivo: el
    servidor vendido rechaza esa ventana al construir su LLM, así que el perfil
    se quedaría sin LLM de agente en vez de compactar antes (P-119).
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise BrainProfilesError(
            f"perfil {perfil!r}: contexto_tokens debe ser un entero de tokens"
        )
    if raw < CONTEXTO_MINIMO:
        raise BrainProfilesError(
            f"perfil {perfil!r}: contexto_tokens={raw} es menor que el mínimo "
            f"de {CONTEXTO_MINIMO} que acepta el servidor de agentes; súbelo o "
            "quita la clave y el perfil se queda sin ventana declarada"
        )
    return raw


def _parse_price(perfil: str, raw: object) -> Price | None:
    """El precio declarado en una tabla `[profiles.price]`, o None si no está.

    Se declara por millón de tokens y en dólares, que es como los proveedores
    lo publican. Las dos mitades hacen falta: un precio de entrada sin el de
    salida no se puede multiplicar por nada, así que la tabla incompleta es un
    error de configuración y no un precio a medias. Un precio de cero es
    válido (un cerebro local no cobra) y se declara igual.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BrainProfilesError(
            f"perfil {perfil!r}: price debe ser una tabla [profiles.price]"
        )
    entrada = _precio_por_millon(
        perfil, raw.get("input_per_million"), "input_per_million"
    )
    salida = _precio_por_millon(
        perfil, raw.get("output_per_million"), "output_per_million"
    )
    return Price(input_per_million=entrada, output_per_million=salida)


def _precio_por_millon(perfil: str, raw: object, clave: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw < 0:
        raise BrainProfilesError(
            f"perfil {perfil!r}: price.{clave} debe ser un número mayor o igual "
            "que 0 (dólares por millón de tokens)"
        )
    return float(raw)


def _parse_models(perfil: str, raw: object) -> tuple[BrainModel, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BrainProfilesError(f"perfil {perfil!r}: models debe ser lista")
    vistos: list[str] = []
    modelos: list[BrainModel] = []
    for item in raw:
        if not isinstance(item, dict):
            raise BrainProfilesError(f"perfil {perfil!r}: cada models debe ser tabla")
        mid = item.get("id", "")
        enabled = item.get("enabled", True)
        status = item.get("status", "active")
        origen = item.get("origen", "manual")
        if not isinstance(mid, str) or not mid:
            raise BrainProfilesError(f"perfil {perfil!r}: modelo sin id")
        if MARCA_VARIANTE in mid:
            raise BrainProfilesError(
                f"perfil {perfil!r}: el id del modelo {mid!r} no puede llevar "
                f"{MARCA_VARIANTE!r}; la variante se pide al usar el modelo"
            )
        if not isinstance(enabled, bool):
            raise BrainProfilesError(
                f"perfil {perfil!r}: enabled de {mid!r} no es bool"
            )
        if status not in MODEL_STATUS:
            raise BrainProfilesError(
                f"perfil {perfil!r}: status de {mid!r} no válido "
                f"(esperado uno de {', '.join(MODEL_STATUS)})"
            )
        if not isinstance(origen, str):
            raise BrainProfilesError(
                f"perfil {perfil!r}: origen de {mid!r} debe ser texto"
            )
        if mid in vistos:
            raise BrainProfilesError(f"perfil {perfil!r}: modelo duplicado {mid!r}")
        vistos.append(mid)
        modelos.append(
            BrainModel(
                id=mid,
                enabled=enabled,
                status=status,
                origen=origen,
                price=_parse_price(perfil, item.get("price")),
                variants=_parse_variantes(perfil, item.get("variants")),
                transport=_parse_transporte(
                    perfil, item.get("transport", TRANSPORTE_HTTP)
                ),
                cache_ttl_s=_parse_cache_ttl(perfil, item.get("cache")),
                reasoning_effort=_parse_reasoning_effort(
                    perfil, item.get("reasoning_effort")
                ),
            )
        )
    return tuple(modelos)


def resolve_api_key(profile: BrainProfile) -> str | None:
    """Resolve the API key only from the environment, never from disk."""
    if not profile.api_key_env:
        return None
    return os.environ.get(profile.api_key_env)


def _documento(state_dir: Path | None):
    import tomlkit

    base = state_dir if state_dir is not None else doctor.default_state_dir()
    path = base / BRAINS_FILENAME
    try:
        return tomlkit.parse(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise BrainProfilesError(f"no se puede leer {path}: {exc}") from exc
    except ValueError as exc:
        raise BrainProfilesError(f"{path} no es TOML válido: {exc}") from exc


def _guardar_documento(state_dir: Path | None, doc) -> None:
    import tomlkit

    base = state_dir if state_dir is not None else doctor.default_state_dir()
    path = base / BRAINS_FILENAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tomlkit.dumps(doc), encoding="utf-8")
    except OSError as exc:
        raise BrainProfilesError(f"no se puede escribir {path}: {exc}") from exc


def _tabla_perfil(doc, name: str):
    for tabla in doc.get("profiles", []):
        if tabla.get("name") == name:
            return tabla
    return None


def conectar_perfil(
    state_dir: Path | None,
    *,
    name: str,
    kind: str,
    base_url: str,
    band: str,
    api_key_env: str,
    modelos: list[BrainModel],
    modelo_por_defecto: str,
) -> None:
    """Crea un perfil con sus modelos (nunca toca la clave)."""
    import tomlkit

    try:
        doc = _documento(state_dir)
    except BrainProfilesError:
        doc = tomlkit.document()
        doc["default_profile"] = name
        doc["profiles"] = tomlkit.aot()
    if _tabla_perfil(doc, name) is not None:
        raise BrainProfilesError(f"perfil {name!r} ya existe: usa toggle/use")
    perfiles = doc.get("profiles")
    if perfiles is None:
        perfiles = tomlkit.aot()
        doc["profiles"] = perfiles
    tabla = tomlkit.table()
    tabla["name"] = name
    tabla["kind"] = kind
    tabla["base_url"] = base_url
    tabla["model"] = modelo_por_defecto
    tabla["band"] = band
    tabla["api_key_env"] = api_key_env
    lista = tomlkit.aot()
    for modelo in modelos:
        fila = tomlkit.table()
        fila["id"] = modelo.id
        fila["enabled"] = modelo.enabled
        fila["status"] = modelo.status
        fila["origen"] = modelo.origen
        # Las declaraciones de B-40 viajan con el modelo, y solo cuando están
        # declaradas: un `transport = "http"` escrito por defecto sería ruido
        # en un fichero que el usuario lee.
        if modelo.transport != TRANSPORTE_HTTP:
            fila["transport"] = modelo.transport
        if modelo.variants:
            fila["variants"] = {
                variante.name: variante.suffix for variante in modelo.variants
            }
        if modelo.cache_ttl_s is not None:
            fila["cache"] = {"ttl_s": modelo.cache_ttl_s}
        if modelo.reasoning_effort is not None:
            fila["reasoning_effort"] = modelo.reasoning_effort
        lista.append(fila)
    tabla["models"] = lista
    perfiles.append(tabla)
    _guardar_documento(state_dir, doc)


def fijar_enabled(
    state_dir: Path | None, perfil: str, modelo: str, enabled: bool
) -> None:
    """Enciende o apaga un modelo del bloque models."""
    doc = _documento(state_dir)
    tabla = _tabla_perfil(doc, perfil)
    if tabla is None:
        raise BrainProfilesError(f"perfil {perfil!r} no existe")
    for fila in tabla.get("models", []):
        if fila.get("id") == modelo:
            fila["enabled"] = enabled
            _guardar_documento(state_dir, doc)
            return
    raise BrainProfilesError(f"modelo {modelo!r} no está en {perfil!r}")


def fijar_defecto(state_dir: Path | None, perfil: str, modelo: str) -> None:
    """Default = perfil + su modelo principal."""
    doc = _documento(state_dir)
    tabla = _tabla_perfil(doc, perfil)
    if tabla is None:
        raise BrainProfilesError(f"perfil {perfil!r} no existe")
    tabla["model"] = modelo
    doc["default_profile"] = perfil
    _guardar_documento(state_dir, doc)
