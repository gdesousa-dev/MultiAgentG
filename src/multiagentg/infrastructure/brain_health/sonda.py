"""Adaptador HTTP del puerto SondaCerebro (infrastructure).

Pide `GET {base_url}/models` y mide lo que tarda. A diferencia de
`brain_discovery.vivo` —que devuelve `[]` ante cualquier error—, distingue un
servidor caído de uno que responde sin modelos, y conserva el código HTTP.

Dos precauciones: no sigue redirecciones (una redirección a otro host llevaría
la cabecera Authorization con la clave) y lee como mucho `MAX_BYTES`.
"""

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from multiagentg.application.brain_routing.sonda import ResultadoSonda

MAX_BYTES = 1024 * 1024


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _describir(exc: BaseException) -> str:
    """Una frase sobre qué falló, sin la URL ni nada que lleve la clave."""
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, BaseException):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return "tiempo agotado"
    if isinstance(exc, ConnectionRefusedError):
        return "conexión rechazada"
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    return type(exc).__name__


def _modelos_de(cuerpo: bytes) -> tuple[str, ...] | None:
    """Los ids de una lista de modelos OpenAI; None si no tiene esa forma."""
    try:
        datos = json.loads(cuerpo.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(datos, dict) or not isinstance(datos.get("data"), list):
        return None
    return tuple(
        sorted(
            {
                item["id"]
                for item in datos["data"]
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
        )
    )


class SondaHttp:
    def probar(
        self, base_url: str, api_key: str | None, timeout_s: float
    ) -> ResultadoSonda:
        if urllib.parse.urlsplit(base_url).scheme not in ("http", "https"):
            return ResultadoSonda(
                alcanzable=False, error="esquema no soportado (solo http o https)"
            )
        pedido = urllib.request.Request(
            base_url.rstrip("/") + "/models", headers={"Accept": "application/json"}
        )
        if api_key:
            pedido.add_header("Authorization", "Bearer " + api_key)
        inicio = time.perf_counter()
        try:
            abrir = urllib.request.build_opener(_SinRedirecciones).open
            with abrir(pedido, timeout=timeout_s) as respuesta:
                estado = respuesta.status
                cuerpo = respuesta.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            return ResultadoSonda(
                alcanzable=True,
                latencia_ms=_ms(inicio),
                http_status=exc.code,
            )
        except (OSError, http.client.HTTPException, ValueError) as exc:
            return ResultadoSonda(alcanzable=False, error=_describir(exc))
        latencia = _ms(inicio)
        if len(cuerpo) > MAX_BYTES:
            return ResultadoSonda(
                alcanzable=True,
                latencia_ms=latencia,
                http_status=estado,
                error="la respuesta pasa de 1 MiB",
            )
        modelos = _modelos_de(cuerpo)
        return ResultadoSonda(
            alcanzable=True,
            latencia_ms=latencia,
            http_status=estado,
            modelos=modelos or (),
            lista_valida=modelos is not None,
        )


def _ms(inicio: float) -> int:
    return int((time.perf_counter() - inicio) * 1000)
