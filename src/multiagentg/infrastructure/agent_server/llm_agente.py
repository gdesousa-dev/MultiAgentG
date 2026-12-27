"""El LLM del agente sale del cerebro que se elige en mag (P-053).

Capa: infrastructure. Une dos cosas que viven en sitios distintos: los perfiles
de cerebro de mag (`brains.toml`, la clave solo en el entorno) y los ajustes del
servidor vendido, donde el agente toma su LLM (`agent_settings.llm`) y donde el
canvas busca un perfil de LLM activo con clave. Sin esto,
el paso «Set up your LLM» de la interfaz dejaba al agente con un modelo de
fábrica y sin clave, aunque el usuario hubiera elegido otro cerebro en el
instalador o en «Cerebros».

Cuándo se escribe en los ajustes del vendor:

- al arrancar el servidor, solo si el vendor no tiene ninguna clave de LLM ni
  perfil activo (un LLM ya configurado a mano no se pisa), y tampoco cuando su
  LLM sigue siendo el ejemplo que el propio vendor publica: ese valor no es una
  configuración de nadie, es la de fábrica que llega con la config vendida
  (P-110);
- al conectar un cerebro que pasa a ser el predeterminado y al elegir otro con
  `/api/brains/use` (son acciones explícitas del usuario sobre mag).

La traducción perfil → LLM es la misma que usa el transporte de mag
(`LiteLLMTransport.complete`): el modelo lleva el prefijo `openai/` si no trae
proveedor, la dirección es la del perfil y, sin clave, vale la convención inerte
`NO_KEY_SENTINEL` (Ollama y los compatibles sin clave la ignoran).

For a direct agent, `llm_del_perfil` also resolves the profile/model
`reasoning_effort`. A routed agent deliberately does not carry that option:
it is not a public `/v1` field, and the existing provider transport resolves it
from the selected profile after routing (P-103).

Desde la decisión del owner (P-053) el perfil que se siembra apunta a `/v1` de
mag cuando el servidor tiene puerto propio (lo tiene con `mag server`): el
agente nombra a su cerebro y quien encamina, vuelca de banda, cuenta y topa es
`/v1`, una sola vez para todos los clientes. Sin puerto conocido se siembra el
perfil directo de siempre.

El vendor se importa de forma perezosa: el módulo se carga y se prueba sin él.

La compactación de contexto (P-119):

El bucle del agente ya sabe resumir: el servidor vendido trae un condensador
que, cuando la conversación se acerca a la ventana del modelo, resume los
eventos antiguos con una llamada al propio LLM del agente —que enrutada por
`/v1` es una llamada más por la puerta— y conserva el original: el evento de
resumen queda en la conversación y los eventos resumidos siguen guardados. Lo
que faltaba es que el condensador sepa cuál es la ventana: sin
`max_input_tokens` el LLM enrutado (`openai/<perfil>`) es un modelo que litellm
no conoce, su ventana efectiva queda en None y el único disparador que queda es
el de número de eventos (240), que para una ventana pequeña llega siempre
tarde: la sesión muere contra la pared del modelo. Por eso el perfil declara
`contexto_tokens` y aquí se traslada al LLM del vendor.
"""

import logging
from pathlib import Path

from multiagentg.domain.brain import (
    BrainProfile,
    partir_variante,
    reasoning_effort_of,
)
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    NO_KEY_SENTINEL,
)
from multiagentg.infrastructure.brain_profiles.profiles import (
    BrainProfilesError,
    load_brain_profiles,
    resolve_api_key,
)

log = logging.getLogger(__name__)

SEMBRADO = "sembrado"
SINCRONIZADO = "sincronizado"
YA_CONFIGURADO = "ya configurado"
SIN_CEREBROS = "sin cerebros"

#: Donde escucha `/v1` de mag: el propio servidor de agentes. La dirección es
#: de loopback siempre (el bind se comprueba al arrancar y `/v1` autentica con
#: el token de sesión), así que el perfil enrutado no abre ningún camino nuevo.
LOOPBACK = "127.0.0.1"


def _ventana(perfil: BrainProfile) -> dict[str, int | None]:
    """La ventana de contexto declarada, como campo del LLM del vendor.

    Se escribe siempre, también cuando el perfil no la declara (None): el LLM
    sembrado se construye sobre el anterior, así que omitirla dejaría puesta la
    ventana del cerebro que se acaba de cambiar (P-119). None devuelve el
    vendor a lo que litellm sepa del modelo, que es lo que había antes.
    """
    return {"max_input_tokens": perfil.contexto_tokens}


def _modelo_resuelto(perfil: BrainProfile, modelo: str) -> str:
    """The id the provider receives for `modelo`, with its variant resolved.

    An agent can name its model with a variant (`modelo#variante`, the same
    syntax the transport already resolves). It is resolved HERE, where the
    profile becomes the agent's LLM, so that the direct profile —the one that
    talks to the brain without `/v1` by the middle— runs against the variant
    too and not against the base id written after the marker. A variant the
    model does not declare is a `VarianteDesconocida`, never a fallback to the
    base id: that would run an agent against a model nobody asked for.
    """
    from multiagentg.domain.brain import resolver_variante, variants_of

    base, _nombre = partir_variante(modelo)
    return resolver_variante(modelo, variants_of(perfil, base))


def _aplicar_superposicion(
    llm: dict[str, str | int | None], superposicion
) -> dict[str, str | int | None]:
    """The agent's `request` overlay, as fields of the LLM the vendor calls.

    The vendored LLM already knows the two shapes: `extra_headers` and
    `litellm_extra_body` (`openhands.sdk.llm.llm.LLM`, applied to every call by
    its own options builder), so the overlay does not need a second transport
    and does not touch the vendor. Without an overlay nothing is written, and
    that is the whole point: what one agent's calls carry, another's do not.

    A credential in an overlay must not reach a log, so its text values are
    registered for redaction where the log redaction lives (`guardia`): a
    pydantic error, a traceback or any line that repeats the seeded LLM would
    otherwise carry it out.
    """
    if superposicion is None or superposicion.vacio():
        return llm
    llm["extra_headers"] = superposicion.cabeceras()
    llm["litellm_extra_body"] = superposicion.cuerpo()
    from multiagentg.infrastructure.agent_server.guardia import registrar_tapados

    valores = list(superposicion.cabeceras().values())
    valores += [
        valor for valor in superposicion.cuerpo().values() if isinstance(valor, str)
    ]
    registrar_tapados(valores)
    return llm


def llm_del_perfil(
    perfil: BrainProfile, modelo: str | None = None, superposicion=None
) -> dict[str, str | int | None]:
    """Los campos de `agent_settings.llm` que corresponden a un cerebro.

    Además del modelo, la dirección y la clave lleva los topes del perfil: lo
    que el perfil limita en `/v1` (`max_tokens`, `timeout_s`) limita también al
    agente, y su ventana de contexto declarada (`contexto_tokens`) es la que el
    condensador del vendor usa para resumir antes de que la conversación pase
    de la ventana (P-119).

    `superposicion` es el `request` del agente declarado: sus cabeceras y sus
    campos de cuerpo viajan con las llamadas de ESE agente (`extra_headers` y
    `litellm_extra_body`, que el vendor aplica a cada una).

    Es el perfil *directo*: el agente habla con el cerebro, sin `/v1` por medio.
    Es lo que se siembra cuando el servidor no tiene puerto propio conocido (una
    app creada a mano, sin `mag server`), y lo que había antes de la decisión
    del owner de enrutar al agente (P-053).
    """
    solicitado = modelo or perfil.model
    nombre = _modelo_resuelto(perfil, solicitado)
    base, _ = partir_variante(solicitado)
    reasoning_effort = reasoning_effort_of(perfil, base)
    llm: dict[str, str | int | None] = {
        "model": nombre if "/" in nombre else f"openai/{nombre}",
        "api_key": resolve_api_key(perfil) or NO_KEY_SENTINEL,
        "max_output_tokens": perfil.max_tokens,
        "timeout": max(1, round(perfil.timeout_s)),
        **_ventana(perfil),
    }
    if reasoning_effort is not None:
        llm["reasoning_effort"] = reasoning_effort
    if perfil.base_url:
        llm["base_url"] = perfil.base_url
    return _aplicar_superposicion(llm, superposicion)


def llm_enrutado(
    perfil: BrainProfile,
    puerto: int,
    token: str,
    modelo: str | None = None,
    superposicion=None,
) -> dict[str, str | int | None]:
    """Los campos de `agent_settings.llm` que apuntan al cerebro por `/v1`.

    Decisión del owner (P-053): «Todas las llamadas del agente deben pasar por
    /v1, centralizando encaminamiento, failover, contabilidad y limites
    presupuestarios». El perfil del vendor deja de nombrar a un cerebro y
    nombra a `/v1` de mag:

    - `model` es `openai/<perfil>` (LiteLLM exige proveedor, y el nombre es el
      del perfil: quien decide el cerebro de cada llamada es el router). Si se
      eligió un modelo concreto del perfil, viaja como
      `openai/<perfil>/<modelo>`, para que elegirlo no se pierda al enrutar;
    - `base_url` es `/v1` del propio servidor, en loopback;
    - `api_key` es el token de sesión: `/v1` autentica con el mismo token que
      el resto de rutas propias, y el canvas da por configurado el LLM solo si
      el perfil activo tiene clave;
    - los topes del cerebro siguen limitando al agente (`max_output_tokens`,
      `timeout`), y su ventana declarada llega como `max_input_tokens`, que es
      el disco que dispara la compactación (P-119);
    - `num_retries` a cero: los reintentos son del router. Los cinco que trae el
      cliente del vendor multiplicaban cada fallo por capas sin que el router ni
      el ledger de salud lo supieran, que es lo que P-053 anotó.
    - la superposición `request` del agente declarado, si la trae: viaja con
      sus llamadas y con las de ningún otro.
    """
    resuelto = _modelo_resuelto(perfil, modelo) if modelo else None
    nombre = resuelto if resuelto and resuelto != perfil.model else None
    llm: dict[str, str | int | None] = {
        "model": f"openai/{perfil.name}" + (f"/{nombre}" if nombre else ""),
        "api_key": token,
        "base_url": f"http://{LOOPBACK}:{puerto}/v1",
        "max_output_tokens": perfil.max_tokens,
        "timeout": max(1, round(perfil.timeout_s)),
        "num_retries": 0,
        **_ventana(perfil),
    }
    return _aplicar_superposicion(llm, superposicion)


def _llm(perfil: BrainProfile, destino, modelo: str | None = None):
    """El LLM de un cerebro: enrutado por `/v1` si se sabe el puerto, directo si no.

    `destino` es `(puerto, token)` del servidor propio, o None cuando la app no
    lo tiene (una app creada a mano): sin puerto al que apuntar, el perfil
    directo de siempre es la única respuesta honesta.
    """
    if destino is None:
        return llm_del_perfil(perfil, modelo)
    puerto, token = destino
    return llm_enrutado(perfil, puerto, token, modelo)


def _modelo_del_ejemplo() -> str | None:
    """El modelo del ejemplo de petición que el vendor publica, o `None`.

    Vive en `START_CONVERSATION_EXAMPLES` (`openhands.agent_server.
    conversation_router`), que es donde el vendor documenta cómo se le manda una
    conversación: `your-model-provider/your-model-name`. No es el valor por
    defecto de ningún campo del vendor, así que no hay una constante suya que
    copiar: se lee de su propio ejemplo, y si el ejemplo cambia la señal cambia
    con él en lugar de quedarse apuntando a una cadena vieja.

    Devuelve `None` si el vendor no está (el módulo se carga y se prueba sin él)
    o si la forma del ejemplo deja de ser la esperada: sin señal no hay
    placeholder que reconocer, y la siembra se decide con las de siempre.
    """
    try:
        from openhands.agent_server.conversation_router import (
            START_CONVERSATION_EXAMPLES,
        )

        modelo = START_CONVERSATION_EXAMPLES[0]["agent"]["llm"]["model"]
    except Exception:
        return None
    return modelo if isinstance(modelo, str) and modelo.strip() else None


def _es_el_ejemplo_del_vendor(modelo: str) -> bool:
    """True si este LLM es el ejemplo que el vendor publica, no una elección.

    `your-model-provider/your-model-name` no lo pone nadie a propósito: es el
    valor con el que la config vendida arranca, y con él el agente no contesta
    a ningún cerebro porque litellm no le encuentra proveedor (P-110). Todo lo
    demás —un modelo con proveedor, un nombre sin proveedor apuntado por
    `base_url` a un servidor propio— es una decisión que se respeta.
    """
    ejemplo = _modelo_del_ejemplo()
    return ejemplo is not None and modelo.strip() == ejemplo.strip()


def _ya_configurado(ajustes) -> bool:
    """True si el vendor tiene un LLM que alguien eligió a propósito.

    Las señales de siempre: una clave presente, o un perfil activado a mano en
    el canvas. Ninguna de las dos basta cuando el modelo es el ejemplo del
    vendor: la config vendida llega con ese LLM y con clave puesta, así que sin
    esta distinción la siembra respondía «ya configurado» y el cerebro de
    `brains.toml` no llegaba nunca al agente (P-110).
    """
    con_senal = ajustes.llm_api_key_is_set or ajustes.active_profile is not None
    if not con_senal:
        return False
    llm = getattr(ajustes.agent_settings, "llm", None)
    return not _es_el_ejemplo_del_vendor(getattr(llm, "model", "") or "")


def _aplicar(
    config, nombre: str, llm: dict[str, str | int | None], *, solo_sin_llm: bool
) -> bool:
    """Guarda el LLM como perfil del vendor y lo activa. `False` si no hizo falta.

    El canvas, en modo local, da por configurado el LLM solo si hay un perfil
    activo con clave: no le basta `agent_settings.llm`. Por eso se escriben las
    dos cosas, como hace la activación de perfiles del propio vendor.
    """
    from openhands.agent_server.persistence import (
        get_llm_profile_store,
        get_settings_store,
    )
    from pydantic import SecretStr

    escrito = False
    cifrado = getattr(config, "cipher", None)

    def actualizar(ajustes):
        nonlocal escrito
        if solo_sin_llm and _ya_configurado(ajustes):
            return ajustes
        campos = {**llm, "api_key": SecretStr(str(llm["api_key"]))}
        if "reasoning_effort" not in campos:
            # model_copy retains omitted values. Restore this field's declared
            # default on a profile transition without changing the pure mapping.
            campos["reasoning_effort"] = (
                type(ajustes.agent_settings.llm)
                .model_fields["reasoning_effort"]
                .default
            )
        nuevo = ajustes.agent_settings.llm.model_copy(update=campos)
        get_llm_profile_store().save(
            nombre, nuevo, include_secrets=True, cipher=cifrado
        )
        ajustes.agent_settings = ajustes.agent_settings.model_copy(
            update={"llm": nuevo}
        )
        ajustes.active_profile = nombre
        escrito = True
        return ajustes

    get_settings_store(config).update(actualizar)
    return escrito


def sembrar_si_vacio(config, state_dir: Path | None = None, destino=None) -> str:
    """Al arrancar: el cerebro predeterminado pasa a ser el LLM del agente si el
    vendor aún no tiene un LLM elegido. No lanza: un fallo aquí no debe impedir
    arrancar el servidor.

    «No tenerlo» es no tener clave ni perfil activo, y también seguir con el
    ejemplo que el vendor publica por modelo: con ese LLM ningún cerebro
    contesta, así que dejarlo no respeta ninguna decisión de nadie (P-110).
    """
    try:
        almacen = load_brain_profiles(state_dir)
    except BrainProfilesError:
        return SIN_CEREBROS
    perfil = almacen.profiles[almacen.default_profile]
    try:
        return (
            SEMBRADO
            if _aplicar(config, perfil.name, _llm(perfil, destino), solo_sin_llm=True)
            else YA_CONFIGURADO
        )
    except Exception as exc:
        log.warning("el LLM del agente no se pudo sembrar: %s", type(exc).__name__)
        return f"sin sembrar: {type(exc).__name__}"


def sincronizar(
    config,
    perfil: str,
    modelo: str | None = None,
    state_dir: Path | None = None,
    destino=None,
) -> str:
    """Tras elegir un cerebro: su LLM pasa a ser el del agente. No lanza."""
    try:
        almacen = load_brain_profiles(state_dir)
        elegido = almacen.profiles.get(perfil)
        if elegido is None:
            return SIN_CEREBROS
        _aplicar(
            config,
            elegido.name,
            _llm(elegido, destino, modelo),
            solo_sin_llm=False,
        )
    except Exception as exc:
        log.warning("el LLM del agente no se pudo sincronizar: %s", type(exc).__name__)
        return f"sin sincronizar: {type(exc).__name__}"
    return SINCRONIZADO
