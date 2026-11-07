"""Adaptador LiteLLM del puerto LLMTransport (infrastructure)."""

import json

import litellm
import openai

from multiagentg.application.brain_routing.transport import (
    LLMTransport,
    TextChunk,
    ToolCall,
    TransportFailure,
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
        return (
            TextChunk(_text_of(choice), _tool_calls_of(choice))
            for choice in _choices_of(response)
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
