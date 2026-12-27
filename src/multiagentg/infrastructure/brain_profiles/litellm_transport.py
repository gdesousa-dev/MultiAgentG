"""Adaptador LiteLLM del puerto LLMTransport (infrastructure).

Es además donde se resuelven, por modelo, la variante (`modelo#variante` ->
id base + sufijo declarado) y el transporte declarado (`websocket` en vez del
HTTP de siempre): B-40. Las dos decisiones viven aquí para que el router, la
escalera y los bandas no cambien.
"""

import json
from dataclasses import replace

import litellm
import openai

from multiagentg.application.brain_routing.transport import (
    Completion,
    LLMTransport,
    RequestOptions,
    TextChunk,
    ToolCall,
    TransportFailure,
    Usage,
)
from multiagentg.domain.brain import (
    TRANSPORTE_WEBSOCKET,
    VarianteDesconocida,
    partir_variante,
    reasoning_effort_of,
    resolver_variante,
    transport_of,
    variants_of,
)
from multiagentg.domain.failures import FailureKind

NO_KEY_SENTINEL = (
    "ollama"  # convención inerte: Ollama y los compatibles sin clave la ignoran
)

# Excepción de litellm -> fallo con el que decide el router, que solo hace
# failover ante TransportFailure (P-067). Gana la primera fila que casa con
# isinstance, así que las específicas van antes que su padre: el desbordamiento
# de contexto y la política de contenido cuelgan de BadRequest, y Timeout cuelga
# de APIConnectionError. Las jerarquías de litellm no cuelgan de su propio
# APIError sino de openai.APIError (medido con litellm real: solo APIError
# hereda de los dos), por eso se captura esa base y lo que no casa con ninguna
# fila (InternalServerError, BadGateway, APIConnectionError, validación de
# respuesta) es UPSTREAM, que es lo que el ledger enfría tras tres fallos
# seguidos. NotFound es INVALID_REQUEST como lo clasifica la propia API (modelo
# o ruta que no existen en ese perfil): el router no salta ante INVALID_REQUEST
# (NO_SALTAN, P-080) y deja el fallo a la vista con el perfil que lo dio.
#
# Reintentos del propio cliente: ninguno (P-054, decisión del agente: la más
# conservadora). Con los 2 que trae el cliente openai un perfil que falla llegaba
# 3 veces al proveedor (medido: un 503 -> 3 conexiones) y el peor caso era
# 3 x timeout_s, sin que el router ni el ledger de salud lo supieran. Los
# reintentos son del router. Para devolverlos, basta subir este número.
REINTENTOS_DEL_CLIENTE = 0

_FALLOS = (
    (litellm.AuthenticationError, FailureKind.AUTHENTICATION),
    (litellm.PermissionDeniedError, FailureKind.PERMISSION),
    (litellm.RateLimitError, FailureKind.RATE_LIMIT),
    (litellm.ContextWindowExceededError, FailureKind.CONTEXT_WINDOW_EXCEEDED),
    (litellm.BadRequestError, FailureKind.INVALID_REQUEST),
    (litellm.UnprocessableEntityError, FailureKind.INVALID_REQUEST),
    (litellm.NotFoundError, FailureKind.INVALID_REQUEST),
    (litellm.Timeout, FailureKind.TIMEOUT),
    (litellm.ServiceUnavailableError, FailureKind.OVERLOADED),
)
_CON_RETRY_AFTER = (FailureKind.RATE_LIMIT, FailureKind.OVERLOADED)


class LiteLLMTransport(LLMTransport):
    """El transporte que el producto cablea en todas partes (B-40).

    Es el mismo de siempre --HTTP con LiteLLM-- salvo que ahora resuelve, por
    perfil, las dos cosas que ``brains.toml`` declara junto a las bandas: la
    variante pedida como `modelo#variante`, que se resuelve al id base más el
    sufijo declarado, y el transporte del modelo, que puede ser `websocket`
    en vez de HTTP. Las dos se deciden AQUÍ, y no en el router, a propósito:
    quien llama (el router con su escalera, el calentamiento, el bench, la
    CLI) no cambia nada, así que el failover tampoco.
    """

    def __init__(self, complete_fn=None, transporte_websocket=None):
        self.complete_fn = complete_fn or litellm.completion
        #: El transporte websocket, para cuando un modelo lo declara. Se
        #: construye al primero que lo pide: importarlo siempre sería pagar
        #: el módulo (y su comprobación) en cada proceso que solo habla HTTP.
        self._transporte_websocket = transporte_websocket

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        base, _ = partir_variante(profile.model)
        perfil = profile if base == profile.model else replace(profile, model=base)
        try:
            modelo = resolver_variante(profile.model, variants_of(perfil, base))
        except VarianteDesconocida as e:
            # Una variante que el modelo no declara es una petición inválida:
            # el router NO salta de cerebro ante ella (NO_SALTAN, P-080), así
            # que el error queda a la vista en vez de resolverse a un modelo
            # que nadie pidió.
            raise TransportFailure(FailureKind.INVALID_REQUEST, str(e)) from e
        destino = perfil if modelo == perfil.model else replace(perfil, model=modelo)
        reasoning_effort = reasoning_effort_of(perfil, base)
        if transport_of(perfil, base) == TRANSPORTE_WEBSOCKET:
            # The selected model and its override are now one destination. A
            # resolved variant id must not hide the source model's declaration.
            destino = replace(destino, models=(), reasoning_effort=reasoning_effort)
            websocket = self._websocket()
            if options is None:
                # No options: the legacy call, without even the argument, so a
                # websocket transport that does not know it keeps working.
                return websocket.complete(destino, messages, api_key, tools=tools)
            return websocket.complete(
                destino, messages, api_key, tools=tools, options=options
            )
        try:
            model_ref = modelo if "/" in modelo else f"openai/{modelo}"
            kwargs = {
                "model": model_ref,
                "messages": messages,
                "api_key": api_key or NO_KEY_SENTINEL,
                "timeout": perfil.timeout_s,
                "max_tokens": perfil.max_tokens,
                "max_retries": REINTENTOS_DEL_CLIENTE,
            }
            if reasoning_effort is not None:
                kwargs["reasoning_effort"] = reasoning_effort
                # The library refuses the option, before calling, for a model
                # name it knows as one without reasoning, and a local server
                # may publish its model under such a name. This only lifts
                # that check: it does not travel in the body.
                kwargs["allowed_openai_params"] = ["reasoning_effort"]
            if perfil.base_url:
                kwargs["api_base"] = perfil.base_url
            if tools:
                # Sin herramientas no se manda el campo: un `tools: []` es un
                # error en varias APIs, y la petición de siempre no cambia.
                kwargs["tools"] = tools
            if options is not None:
                # After the brain's own value: what the request asks for wins.
                _aplicar_opciones(kwargs, perfil, options)
            response = self.complete_fn(**kwargs)
        except openai.APIError as e:
            raise _fallo_de(e, options) from e
        return Completion(
            tuple(
                TextChunk(_text_of(choice), _tool_calls_of(choice), _finish_of(choice))
                for choice in _choices_of(response)
            ),
            _uso_de(response),
        )

    def _websocket(self):
        if self._transporte_websocket is None:
            from multiagentg.infrastructure.brain_profiles.transporte_websocket import (
                TransporteWebsocket,
            )

            self._transporte_websocket = TransporteWebsocket()
        return self._transporte_websocket


def _fallo_de(
    exc: openai.APIError, options: RequestOptions | None = None
) -> TransportFailure:
    """El TransportFailure que corresponde a una excepción de litellm.

    Su texto se guarda con la salud del proveedor, así que no lleva los valores de
    la superposición con la que se llamó: hay proveedores que los repiten.
    """
    texto = str(exc)
    if options is not None and options.overlay is not None:
        texto = options.overlay.covered(texto)
    for clase, kind in _FALLOS:
        if isinstance(exc, clase):
            retry = _retry_after_ms(exc) if kind in _CON_RETRY_AFTER else None
            return TransportFailure(kind, texto, retry)
    return TransportFailure(FailureKind.UPSTREAM, texto)


def _aplicar_opciones(kwargs: dict, perfil, options: RequestOptions) -> None:
    """Vuelca las opciones de la petición en la llamada a LiteLLM (spec 039).

    Solo se escribe lo que la petición pidió, y el tope de salida pedido solo
    puede BAJAR el que declara el perfil: un arnés no sube el techo que el
    perfil posee. La sesión viaja con esta petición y en ningún otro sitio.
    """
    if options.max_tokens is not None:
        kwargs["max_tokens"] = min(options.max_tokens, perfil.max_tokens)
    for campo in (
        "temperature",
        "top_p",
        "reasoning_effort",
        "tool_choice",
        "parallel_tool_calls",
    ):
        valor = getattr(options, campo)
        if valor is not None:
            kwargs[campo] = valor
    overlay = options.overlay_for(perfil.name)
    if overlay is not None:
        if overlay.headers:
            kwargs["extra_headers"] = dict(overlay.headers)
        if overlay.body:
            kwargs["extra_body"] = dict(overlay.body)
    if options.session_id is not None:
        # `litellm_session_id` is the session the library reads (it fills a
        # provider's own affinity header from it); the explicit header is what
        # reaches every other backend, the one the websocket handshake sends.
        kwargs["litellm_session_id"] = options.session_id
        kwargs["extra_headers"] = {
            **kwargs.get("extra_headers", {}),
            "x-litellm-session-id": options.session_id,
        }


def _finish_of(choice) -> str | None:
    """La razón de cierre que el proveedor dio para esta elección, o None."""
    valor = _campo_de(choice, "finish_reason")
    return valor if isinstance(valor, str) and valor else None


def _retry_after_ms(exc: Exception) -> int | None:
    """Segundos de la cabecera Retry-After a ms; None si ausente o mala."""
    try:
        headers = getattr(getattr(exc, "response", None), "headers", None)
        valor = headers.get("retry-after") if headers else None
    except Exception:
        return None
    if valor is None:
        return None
    try:
        segundos = int(str(valor).strip())
    except ValueError, TypeError:
        return None
    return max(0, segundos) * 1000 if segundos >= 0 else None


def _choices_of(response):
    """ModelResponse real e imitaciones dict: dos formas honestas, nada más."""
    if isinstance(response, dict):
        return response.get("choices", [])
    return getattr(response, "choices", []) or []


def _campo_de(objeto, nombre: str):
    """El campo de un objeto o de un dict, o None si no está."""
    if objeto is None:
        return None
    if isinstance(objeto, dict):
        return objeto.get(nombre)
    return getattr(objeto, nombre, None)


def _entero_de(objeto, *nombres) -> int | None:
    """El primero de esos campos que sea un entero; None si ninguno lo es.

    Un campo que existe pero no es entero (None, un float, texto) se salta en
    vez de convertirse: copiar lo que el proveedor dijo es una cosa, y deducir
    un número que no mandó es otra (P-115).
    """
    for nombre in nombres:
        valor = _campo_de(objeto, nombre)
        if isinstance(valor, bool) or not isinstance(valor, int):
            continue
        return valor
    return None


def _detalles_de(uso, *nombres):
    """El primero de esos sub-objetos (`prompt_tokens_details`, etc.)."""
    for nombre in nombres:
        detalle = _campo_de(uso, nombre)
        if isinstance(detalle, dict) or detalle is not None:
            return detalle
    return None


def _primero(*valores) -> int | None:
    """El primero que no sea None (un 0 contado es un valor, no una ausencia)."""
    for valor in valores:
        if valor is not None:
            return valor
    return None


def _uso_de(response) -> Usage | None:
    """Lo que el proveedor contó de esta respuesta, o None si no contó nada.

    Dos proveedores no escriben el mismo uso: `prompt_tokens`/`completion_tokens`
    son el nombre de la API de chat y `input_tokens`/`output_tokens` el de la de
    respuestas, y los tokens servidos de caché, escritos en caché y de
    razonamiento viven en `prompt_tokens_details`/`completion_tokens_details`
    (OpenAI) o en campos propios planos (`cache_read_input_tokens`,
    `cache_creation_input_tokens`, `reasoning_tokens`, Anthropic). Se leen las
    dos formas y gana la primera que trae un entero.

    Lo que no se lee en ninguna no se inventa: un campo ausente se queda ausente
    en el `Usage`. Un uso cuyos campos son todos cero tampoco es un uso: el
    cliente de openai que litellm lleva dentro rellena `prompt_tokens = 0` y
    sus hermanos cuando el proveedor no manda el campo (medido: un servidor
    que no contesta `usage` llega aquí como 0/0/0), y un cero se lee como
    «el proveedor contó cero». Como nadie contó nada, el `Usage` es None --que
    es exactamente lo que había antes de que este campo existiera.
    """
    uso = _campo_de(response, "usage")
    if uso is None:
        return None
    entrada = _detalles_de(uso, "prompt_tokens_details", "input_tokens_details")
    salida = _detalles_de(uso, "completion_tokens_details", "output_tokens_details")
    usage = Usage(
        prompt_tokens=_entero_de(uso, "prompt_tokens", "input_tokens"),
        completion_tokens=_entero_de(uso, "completion_tokens", "output_tokens"),
        total_tokens=_entero_de(uso, "total_tokens"),
        cache_read_tokens=_primero(
            _entero_de(entrada, "cached_tokens"),
            _entero_de(uso, "cache_read_input_tokens"),
        ),
        cache_write_tokens=_primero(
            _entero_de(entrada, "cache_creation_tokens"),
            _entero_de(uso, "cache_creation_input_tokens"),
        ),
        reasoning_tokens=_primero(
            _entero_de(salida, "reasoning_tokens"),
            _entero_de(uso, "reasoning_tokens"),
        ),
    )
    contado = usage.payload()
    if not contado or not any(contado.values()):
        return None
    return usage


def _text_of(choice):
    message = (
        choice.get("message")
        if isinstance(choice, dict)
        else getattr(choice, "message", None)
    )
    if message is None:
        return ""
    if isinstance(message, dict):
        return message.get("content") or ""
    return getattr(message, "content", None) or ""


def _tool_calls_of(choice):
    """Las llamadas nativas (`message.tool_calls`) de una elección (P-066).

    Vacío si no hay: una respuesta de texto es el caso normal. Cada entrada trae
    su `function.name` y sus `function.arguments` (un JSON en texto); los
    proveedores que ya lo entregan parseado se serializan de vuelta, para que
    `ToolCall.arguments` sea siempre texto.
    """
    message = (
        choice.get("message")
        if isinstance(choice, dict)
        else getattr(choice, "message", None)
    )
    llamadas = (
        message.get("tool_calls")
        if isinstance(message, dict)
        else getattr(message, "tool_calls", None)
    ) or []
    return tuple(_tool_call_de(entrada) for entrada in llamadas if entrada is not None)


def _tool_call_de(entrada) -> ToolCall:
    if isinstance(entrada, dict):
        ident, funcion = entrada.get("id"), entrada.get("function")
    else:
        ident, funcion = (
            getattr(entrada, "id", None),
            getattr(entrada, "function", None),
        )
    if isinstance(funcion, dict):
        nombre, argumentos = funcion.get("name"), funcion.get("arguments")
    else:
        nombre = getattr(funcion, "name", None)
        argumentos = getattr(funcion, "arguments", None)
    return ToolCall(str(ident or ""), str(nombre or ""), _argumentos_de(argumentos))


def _argumentos_de(valor) -> str:
    """Los argumentos de una llamada como texto, que es como los da la API."""
    if isinstance(valor, str):
        return valor
    if isinstance(valor, dict | list):
        return json.dumps(valor, ensure_ascii=False)
    return ""
