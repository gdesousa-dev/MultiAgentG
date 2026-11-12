"""Adaptador LiteLLM del puerto LLMTransport (infrastructure)."""

import json

import litellm
import openai

from multiagentg.application.brain_routing.transport import (
    Completion,
    LLMTransport,
    TextChunk,
    ToolCall,
    TransportFailure,
    Usage,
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
    def __init__(self, complete_fn=None):
        self.complete_fn = complete_fn or litellm.completion

    def complete(self, profile, messages, api_key, *, tools=None):
        try:
            model_ref = (
                profile.model if "/" in profile.model else f"openai/{profile.model}"
            )
            kwargs = {
                "model": model_ref,
                "messages": messages,
                "api_key": api_key or NO_KEY_SENTINEL,
                "timeout": profile.timeout_s,
                "max_tokens": profile.max_tokens,
                "max_retries": REINTENTOS_DEL_CLIENTE,
            }
            if profile.base_url:
                kwargs["api_base"] = profile.base_url
            if tools:
                # Sin herramientas no se manda el campo: un `tools: []` es un
                # error en varias APIs, y la petición de siempre no cambia.
                kwargs["tools"] = tools
            response = self.complete_fn(**kwargs)
        except openai.APIError as e:
            raise _fallo_de(e) from e
        return Completion(
            tuple(
                TextChunk(_text_of(choice), _tool_calls_of(choice))
                for choice in _choices_of(response)
            ),
            _uso_de(response),
        )


def _fallo_de(exc: openai.APIError) -> TransportFailure:
    """El TransportFailure que corresponde a una excepción de litellm."""
    for clase, kind in _FALLOS:
        if isinstance(exc, clase):
            retry = _retry_after_ms(exc) if kind in _CON_RETRY_AFTER else None
            return TransportFailure(kind, str(exc), retry)
    return TransportFailure(FailureKind.UPSTREAM, str(exc))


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
