"""Direct web search provider clients over standard-library HTTP (N-22).

Layer: infrastructure (2). Four providers besides Tavily are spoken to here,
each with its own protocol, and every one of them answers in the one shape the
pipeline already understands: `{titulo, url, resumen}`.

What this module is, and is not:

- **it is the client of each provider**, below the pipeline: `web/search.py`
  decides the policy, the gate, the rate and the accounting, and `providers.py`
  is the closed registry that says which name answers where and with which
  secret. This module makes the one request each provider documents and
  normalizes its answer; it decides nothing about who may search or what it
  costs;
- **it is not a second search route**: the pipeline calls it through the `ask`
  port it already had, so the legacy route and the agent tool keep their
  contracts;
- **it carries no key anywhere but the request header**: a key is read from the
  environment by the name the registry declares, never written, logged or
  returned, and an error never repeats a header, a body or an exception text.

Transport is standard-library HTTP with environment proxies and redirects
disabled: a redirect would hand the key to whoever the destination says, and an
environment proxy would read it on the way. One monotonic wall deadline covers
connection, send, headers and the whole body, and the body is read incrementally
to a fixed cap instead of trusting a length.
"""

import http.client
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from typing import Any

from multiagentg.domain.websearch import SearchProvider
from multiagentg.infrastructure.brain_health import sonda

#: One wall deadline for a whole query: connection, send, headers and body.
DEADLINE_S = 30.0

#: Size cap of one answer. A search answer is JSON with a handful of results; a
#: provider past this is not answering the question, and one byte more betrays it.
MAX_BYTES = 2 * 1024 * 1024

#: The query length each provider documents as its own limit.
FIRECRAWL_MAX_QUERY = 500
TINYFISH_MAX_QUERY = 2000

#: How many characters of a summary travel in an answer.
SUMMARY_MAX = 500

#: The longest `Retry-After` copied into an error: a header, not a payload.
RETRY_AFTER_MAX = 64

#: How long the abandoned thread is given to die once its sockets are shut down.
_THREAD_GRACE_S = 5.0


class ProviderSearchError(ValueError):
    """A provider could not be asked, or its answer could not be used."""


def _error(label: str, detail: str) -> ProviderSearchError:
    return ProviderSearchError(f"{label}: {detail}")


def _require_key(provider: SearchProvider, api_key: str) -> None:
    """Refuse before any request is built: an absent key is exactly `""`.

    A key is never stripped: `" "` is a key the provider will reject if it
    wants to, and trimming it would change a credential that was written.
    """
    if api_key == "":
        raise _error(provider.label, f"{provider.secret_name} is not configured")


def _require_query(provider: SearchProvider, query: str, maximo: int) -> None:
    if len(query) > maximo:
        raise _error(provider.label, f"query exceeds {maximo} characters")


def _deadline() -> sonda._Plazo:
    """The wall deadline of one query, monotonic from this instant."""
    return sonda._Plazo(DEADLINE_S)


def _opener(plazo: sonda._Plazo):
    """The urllib opener of every query: no environment proxy, no redirect.

    The empty `ProxyHandler` removes the one `build_opener` installs from the
    environment, and the redirect handler refuses every 3xx before the request
    could be handed (with its key) to another destination.
    """
    return sonda._abridor(plazo, sin_proxy=True)


def _open(pedido: urllib.request.Request, plazo: sonda._Plazo):
    """Open one prepared request under the deadline, with no proxy and no redirect."""
    plazo.comprobar()
    abrir = _opener(plazo).open
    return abrir(pedido, timeout=max(plazo.restante(), sonda._TIMEOUT_MINIMO_S))


def _retry_after(valor: str | None) -> str:
    """The suffix of a standard `Retry-After`, or '' when the value is not one.

    Only 1-10 ASCII digits or an HTTP-date `email.utils.parsedate_to_datetime`
    accepts, with no control characters and at most 64 ASCII characters: the
    value is copied as it came, never reinterpreted.
    """
    if not valor or len(valor) > RETRY_AFTER_MAX:
        return ""
    if any(ord(caracter) < 32 or ord(caracter) > 126 for caracter in valor):
        return ""
    if all(caracter in "0123456789" for caracter in valor):
        return f"\nRetry-After: {valor}" if len(valor) <= 10 else ""
    try:
        parsedate_to_datetime(valor)
    except TypeError, ValueError:
        return ""
    return f"\nRetry-After: {valor}"


def _failure(provider: SearchProvider, exc: Exception) -> ProviderSearchError:
    """The fixed form of a failure, or the failure itself when it is not one of ours.

    No body, exception text, URL, header or credential is repeated: an HTTP
    error keeps only its status and a standard `Retry-After`.
    """
    if isinstance(exc, urllib.error.HTTPError):
        reintento = _retry_after(
            exc.headers.get("Retry-After") if exc.headers else None
        )
        codigo = int(exc.code)
        exc.close()
        return _error(provider.label, f"HTTP {codigo}{reintento}")
    if isinstance(exc, TimeoutError):
        return _error(provider.label, "request timed out")
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, TimeoutError):
            return _error(provider.label, "request timed out")
        return _error(provider.label, "network failure")
    if isinstance(exc, (OSError, http.client.HTTPException, ValueError)):
        return _error(provider.label, "network failure")
    if isinstance(exc, Exception):
        # Anything the transport may still raise keeps the fixed form: no
        # exception type or text (which could carry a credential) leaks.
        return _error(provider.label, "network failure")
    raise exc


def _fetch(
    provider: SearchProvider, pedido: urllib.request.Request, plazo: sonda._Plazo
) -> tuple[int, bytes, str]:
    """Send one prepared request inside a hard wall, or answer the fixed error.

    The request runs in a thread the deadline can abandon: a socket timeout is
    per operation, so a server that drips or stalls would keep one read alive
    past the budget, and the DNS of the name has no timeout of its own. When the
    deadline passes, the sockets the opener registered are shut down
    (`plazo.cortar`, the same wall `web/fetch.py` uses) and the answer is the
    timeout form, never a truncated body.

    The `Retry-After` of the answer travels with the status, already validated:
    the error forms of every status rule (any non-2xx, and Firecrawl's
    non-200) append it when it is standard.
    """
    salida: list[tuple[int, bytes, str] | Exception] = []

    def trabajo() -> None:
        try:
            with _open(pedido, plazo) as respuesta:
                estado = int(respuesta.status)
                reintento = _retry_after(
                    respuesta.headers.get("Retry-After")
                    if respuesta.headers is not None
                    else None
                )
                cuerpo = sonda._leer_acotado(respuesta, MAX_BYTES, plazo)
        except Exception as exc:
            salida.append(exc)
            return
        salida.append((estado, cuerpo, reintento))

    hilo = threading.Thread(target=trabajo, name="websearch", daemon=True)
    hilo.start()
    hilo.join(max(plazo.restante(), 0))
    if hilo.is_alive():
        plazo.cortar()
        hilo.join(_THREAD_GRACE_S)
        raise _error(provider.label, "request timed out")
    if not salida:
        raise _error(provider.label, "network failure")
    resultado = salida[0]
    if isinstance(resultado, Exception):
        raise _failure(provider, resultado) from None
    estado, cuerpo, reintento = resultado
    if len(cuerpo) > MAX_BYTES:
        raise _error(provider.label, "response exceeds 2 MiB")
    return estado, cuerpo, reintento


def _json_body(cuerpo: dict[str, Any]) -> bytes:
    return json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")


def _decoded(cuerpo: bytes, provider: SearchProvider) -> dict[str, Any]:
    """The answer as an object, decoded strictly: one JSON object or the fixed error."""
    try:
        datos = json.loads(cuerpo.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError, RecursionError:
        raise _error(provider.label, "invalid response") from None
    if not isinstance(datos, dict):
        raise _error(provider.label, "invalid response")
    return datos


def _url(valor: Any) -> str | None:
    """The URL as it came when it is worth following, or None to skip the item."""
    if isinstance(valor, str) and valor.strip():
        return valor
    return None


def _item(titulo: str, url: str, resumen: str) -> dict[str, str]:
    return {"titulo": titulo, "url": url, "resumen": resumen[:SUMMARY_MAX]}


def _array(datos: dict[str, Any], clave: str, provider: SearchProvider) -> list:
    """The provider's result array, or an invalid answer: a shape is not emptiness."""
    items = datos.get(clave)
    if not isinstance(items, list):
        raise _error(provider.label, "invalid response")
    return items


def _exa(provider: SearchProvider, datos: dict[str, Any]) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for item in _array(datos, "results", provider):
        if len(salida) >= provider.max_results:
            break
        if not isinstance(item, dict):
            continue
        titulo = item.get("title")
        url = _url(item.get("url"))
        highlights = item.get("highlights", [])
        if not isinstance(titulo, str) or url is None:
            continue
        if not isinstance(highlights, list) or not all(
            isinstance(trozo, str) for trozo in highlights
        ):
            continue
        salida.append(_item(titulo, url, "\n".join(highlights)))
    return salida


def _firecrawl(provider: SearchProvider, datos: dict[str, Any]) -> list[dict[str, str]]:
    if datos.get("success") is not True:
        raise _error(provider.label, "invalid response")
    data = datos.get("data")
    if not isinstance(data, dict):
        raise _error(provider.label, "invalid response")
    salida: list[dict[str, str]] = []
    for item in _array(data, "web", provider):
        if len(salida) >= provider.max_results:
            break
        if not isinstance(item, dict):
            continue
        titulo = item.get("title", "")
        resumen = item.get("description", "")
        url = _url(item.get("url"))
        if not isinstance(titulo, str) or not isinstance(resumen, str) or url is None:
            continue
        salida.append(_item(titulo, url, resumen))
    return salida


def _parallel(provider: SearchProvider, datos: dict[str, Any]) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for item in _array(datos, "results", provider):
        if len(salida) >= provider.max_results:
            break
        if not isinstance(item, dict):
            continue
        titulo = item.get("title")
        titulo = "" if titulo is None else titulo
        url = _url(item.get("url"))
        excerpts = item.get("excerpts")
        if not isinstance(titulo, str) or url is None:
            continue
        if not isinstance(excerpts, list) or not all(
            isinstance(trozo, str) for trozo in excerpts
        ):
            continue
        salida.append(_item(titulo, url, "\n".join(excerpts)))
    return salida


def _tinyfish(provider: SearchProvider, datos: dict[str, Any]) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for item in _array(datos, "results", provider):
        if len(salida) >= provider.max_results:
            break
        if not isinstance(item, dict):
            continue
        titulo = item.get("title")
        resumen = item.get("snippet")
        url = _url(item.get("url"))
        if not isinstance(titulo, str) or not isinstance(resumen, str) or url is None:
            continue
        salida.append(_item(titulo, url, resumen))
    return salida


def _search(
    provider: SearchProvider,
    pedido: urllib.request.Request,
    normalizar,
) -> list[dict[str, str]]:
    """Ask once and normalize: one deadline, one request, one answer."""
    plazo = _deadline()
    _, cuerpo, _ = _fetch(provider, pedido, plazo)
    return normalizar(provider, _decoded(cuerpo, provider))


def _search_firecrawl(
    provider: SearchProvider, pedido: urllib.request.Request
) -> list[dict[str, str]]:
    """Firecrawl accepts exactly HTTP 200; any other status is the fixed HTTP error."""
    plazo = _deadline()
    estado, cuerpo, reintento = _fetch(provider, pedido, plazo)
    if estado != 200:
        raise _error(provider.label, f"HTTP {estado}{reintento}")
    return _firecrawl(provider, _decoded(cuerpo, provider))


def exa(
    provider: SearchProvider, query: str, api_key: str = ""
) -> list[dict[str, str]]:
    """Ask Exa, in its own protocol, for the first valid results of one query."""
    _require_key(provider, api_key)
    pedido = urllib.request.Request(
        provider.endpoint,
        data=_json_body(
            {
                "query": query,
                "type": "auto",
                "numResults": provider.max_results,
                "contents": {"highlights": True},
            }
        ),
        headers={"x-api-key": api_key, "Content-Type": "application/json"},
        method="POST",
    )
    return _search(provider, pedido, _exa)


def firecrawl(
    provider: SearchProvider, query: str, api_key: str = ""
) -> list[dict[str, str]]:
    """Ask Firecrawl, in its own protocol, for the first valid results of one query."""
    _require_key(provider, api_key)
    _require_query(provider, query, FIRECRAWL_MAX_QUERY)
    pedido = urllib.request.Request(
        provider.endpoint,
        data=_json_body({"query": query, "limit": provider.max_results}),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    return _search_firecrawl(provider, pedido)


def parallel(
    provider: SearchProvider, query: str, api_key: str = ""
) -> list[dict[str, str]]:
    """Ask Parallel, in its own protocol, for the first valid results of one query."""
    _require_key(provider, api_key)
    pedido = urllib.request.Request(
        provider.endpoint,
        data=_json_body(
            {
                "objective": query,
                "search_queries": [query],
                "advanced_settings": {"max_results": provider.max_results},
            }
        ),
        headers={"x-api-key": api_key, "Content-Type": "application/json"},
        method="POST",
    )
    return _search(provider, pedido, _parallel)


def tinyfish(
    provider: SearchProvider, query: str, api_key: str = ""
) -> list[dict[str, str]]:
    """Ask TinyFish, in its own protocol, for the first valid results of one query.

    Its key is optional: with none the header is omitted and the provider's own
    answer decides (it may serve a free allowance or refuse with a 401). An
    empty string is the only absence; every nonempty value is sent unchanged.
    """
    _require_query(provider, query, TINYFISH_MAX_QUERY)
    parametros = urllib.parse.urlencode(
        {"query": query, "location": "US", "language": "en"}
    )
    cabeceras = {"X-API-Key": api_key} if api_key != "" else {}
    pedido = urllib.request.Request(
        f"{provider.endpoint}?{parametros}", headers=cabeceras, method="GET"
    )
    return _search(provider, pedido, _tinyfish)
