"""Adaptador LiteLLM del puerto LLMTransport (infrastructure)."""

import litellm

from multiagentg.application.brain_routing.transport import (
    LLMTransport,
    TextChunk,
    TransportFailure,
)
from multiagentg.domain.failures import FailureKind

NO_KEY_SENTINEL = (
    "ollama"  # convención inerte: Ollama y los compatibles sin clave la ignoran
)


class LiteLLMTransport(LLMTransport):
    def __init__(self, complete_fn=None):
        self.complete_fn = complete_fn or litellm.completion

    def complete(self, profile, messages, api_key):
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
            }
            if profile.base_url:
                kwargs["api_base"] = profile.base_url
            response = self.complete_fn(**kwargs)
        except litellm.AuthenticationError as e:
            raise TransportFailure(FailureKind.AUTHENTICATION, str(e)) from e
        except litellm.RateLimitError as e:
            raise TransportFailure(
                FailureKind.RATE_LIMIT, str(e), _retry_after_ms(e)
            ) from e
        except litellm.ContextWindowExceededError as e:
            raise TransportFailure(FailureKind.CONTEXT_WINDOW_EXCEEDED, str(e)) from e
        except litellm.Timeout as e:
            # Tampoco cuelga de litellm.APIError (medido 2026-09-30 con un
            # servidor que no contesta): sin esto, el tope de espera acabaría
            # en un 500 pelado.
            raise TransportFailure(FailureKind.TIMEOUT, str(e)) from e
        except litellm.InternalServerError as e:
            # Jerarquía propia (no cuelga de litellm.APIError): es lo que
            # litellm levanta cuando el endpoint no responde (medido 2026-09-24
            # contra 127.0.0.1:9). Sin esto, Ollama apagado = 500 pelado.
            raise TransportFailure(FailureKind.UPSTREAM, str(e)) from e
        except litellm.APIError as e:
            raise TransportFailure(FailureKind.UPSTREAM, str(e)) from e
        return (TextChunk(_text_of(choice)) for choice in _choices_of(response))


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
