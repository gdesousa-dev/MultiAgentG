"""Adaptador HTTP del puerto SondaCerebro (infrastructure).

Pide `GET {base_url}/models` y mide lo que tarda. Es el ÚNICO camino que hay para
preguntarle a un cerebro qué modelos sirve: `mag health` usa el resultado entero
y `brain_discovery.vivo` lo reduce a la lista de ids (P-071). Distingue un
servidor caído de uno que responde sin modelos y conserva el código HTTP.

La URL la escribe el usuario (o la interfaz), así que la petición se acota:

- solo http y https (con file:// se leería un fichero local como lista);
- no sigue redirecciones: urllib reenviaría la cabecera Authorization al
  destino, sea de quien sea, y quien redirige da una URL mal escrita, no un
  destino nuevo;
- lee como mucho `MAX_BYTES` y como mucho `timeout_s` segundos EN TOTAL: el
  timeout del socket es por lectura y un servidor que gotea un byte cada pocos
  segundos nunca lo dispara.

El loopback y la red local siguen permitidos: Ollama en la misma máquina es el
caso normal.
"""

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from multiagentg.application.brain_routing.sonda import ResultadoSonda

ESQUEMAS_PERMITIDOS = ("http", "https")
# Una lista de modelos real pesa de decenas a cientos de KB y la de un agregador
# puede pasar de 1 MiB: 4 MiB de margen sin dejar que un servidor llene la memoria.
MAX_BYTES = 4 * 1024 * 1024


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


def _leer_acotado(respuesta, maximo: int, plazo_s: float) -> bytes:
    """Lee hasta `maximo` + 1 bytes (uno de más delata que se pasó) y `plazo_s` s.

    Lanza TimeoutError si el cuerpo no termina a tiempo.
    """
    limite_tiempo = time.monotonic() + plazo_s
    partes: list[bytes] = []
    total = 0
    while total <= maximo:
        trozo = respuesta.read1(min(65536, maximo + 1 - total))
        if not trozo:
            break
        total += len(trozo)
        partes.append(trozo)
        if time.monotonic() > limite_tiempo:
            raise TimeoutError("respuesta demasiado lenta")
    return b"".join(partes)


def _tope_legible(maximo: int) -> str:
    mib = 1024 * 1024
    return (
        f"{maximo // mib} MiB"
        if maximo >= mib and maximo % mib == 0
        else (f"{maximo} bytes")
    )


class SondaHttp:
    def probar(
        self, base_url: str, api_key: str | None, timeout_s: float
    ) -> ResultadoSonda:
        try:
            esquema = urllib.parse.urlsplit(base_url).scheme
        except ValueError:
            esquema = ""
        if esquema not in ESQUEMAS_PERMITIDOS:
            return ResultadoSonda(
                alcanzable=False, error="esquema no soportado (solo http o https)"
            )
        inicio = time.perf_counter()
        try:
            pedido = urllib.request.Request(
                base_url.rstrip("/") + "/models",
                headers={"Accept": "application/json"},
            )
            if api_key:
                pedido.add_header("Authorization", "Bearer " + api_key)
            abrir = urllib.request.build_opener(_SinRedirecciones).open
            with abrir(pedido, timeout=timeout_s) as respuesta:
                estado = respuesta.status
                cuerpo = _leer_acotado(respuesta, MAX_BYTES, timeout_s)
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
                error=f"la respuesta pasa de {_tope_legible(MAX_BYTES)}",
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
