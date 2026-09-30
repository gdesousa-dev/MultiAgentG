"""De dónde salen los modelos: catálogo offline y lista viva del servidor."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from multiagentg.domain.brain import BrainModel

try:
    import litellm

    _COSTOS: dict[str, object] = dict(litellm.model_cost)
except Exception:
    _COSTOS = {}

_PREFIJOS: dict[str, tuple[str, ...]] = {
    "openai": ("gpt-", "o1", "o3", "o4", "chatgpt-", "dall-e-", "whisper-", "tts-"),
    "gemini": ("gemini/",),
    "nvidia_nim": ("nvidia_nim/",),
    "anthropic": ("claude-",),
    "groq": ("groq/",),
    "mistral": ("mistral/",),
    "deepseek": ("deepseek/",),
    "ollama": ("ollama/",),
    "openrouter": ("openrouter/",),
}


def _muestra_ruido(clave: str) -> bool:
    base = clave.split("/")[-1]
    return any(
        tag in base
        for tag in (
            "transcribe",
            "realtime",
            "audio",
            "sora",
            "embed",
            "tts",
            "whisper",
            "rerank",
            "moderation",
            "container",
            "codex",
            "computer-use",
        )
    )


def proveedores_conocidos() -> list[str]:
    """Nombres prefabricados del catálogo para escoger."""
    return sorted(_PREFIJOS)


def catalogo(proveedor: str) -> list[str]:
    """Ids conocidos offline para un proveedor (vacío si no se conoce)."""
    prefijos = _PREFIJOS.get(proveedor, (proveedor + "/",))
    ids = [
        clave.split("/")[-1]
        for clave in _COSTOS
        if isinstance(clave, str)
        and clave.startswith(prefijos)
        and not _muestra_ruido(clave)
    ]
    return sorted(set(ids))


def normalizar_base_url(proveedor: str, base_url: str) -> str:
    """La base_url como la espera el cliente OpenAI-compatible del proveedor.

    Ollama contesta a la API compatible solo bajo /v1 (con la URL pelada, que
    es lo que se copia del propio servidor, /models da 404 y el perfil quedaba
    apuntando a una ruta que no existe). Se añade cuando falta y no se duplica;
    el resto de proveedores se devuelve tal cual (P-032).
    """
    if proveedor != "ollama" or not base_url:
        return base_url
    base = base_url.rstrip("/")
    return base if base.endswith("/v1") else base + "/v1"


def aviso_sin_vivos(base_url: str) -> str:
    """Texto para cuando el servidor no listó ningún modelo."""
    return (
        "0 modelos en vivo: el servidor no respondió en "
        + base_url.rstrip("/")
        + "/models. Los modelos listados son del catálogo y pueden no estar "
        "instalados: revisa la base_url o si el servidor está en marcha."
    )


ESQUEMAS_PERMITIDOS = ("http", "https")
# Una lista de modelos real pesa de decenas a cientos de KB; 4 MiB de margen.
MAX_BYTES_RESPUESTA = 4 * 1024 * 1024


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _leer_acotado(respuesta, maximo: int, plazo_seg: float) -> bytes:
    """Lee como mucho `maximo` bytes y como mucho `plazo_seg` segundos.

    El timeout del socket es por lectura: un servidor que gotea un byte cada
    pocos segundos nunca lo dispara, por eso hay además un plazo total.
    """
    limite_tiempo = time.monotonic() + plazo_seg
    partes: list[bytes] = []
    total = 0
    while True:
        trozo = respuesta.read1(min(65536, maximo + 1 - total))
        if not trozo:
            return b"".join(partes)
        total += len(trozo)
        if total > maximo:
            raise ValueError("respuesta demasiado grande")
        if time.monotonic() > limite_tiempo:
            raise TimeoutError("respuesta demasiado lenta")
        partes.append(trozo)


def vivo(base_url: str, api_key: str = "", timeout_seg: int = 10) -> list[str]:
    """Ids que sirve el servidor en /v1/models ([] si no responde).

    La base_url la escribe el usuario (o la UI): la petición se acota para que
    no sirva de palanca contra otros destinos (P-033). Solo http y https (con
    file:// se leería un fichero local como lista de modelos); ningún redirect
    se sigue (urllib reenvía la cabecera Authorization al destino, sea de quien
    sea; quien redirige da una URL mal escrita, no un destino nuevo); la
    respuesta tiene tope de bytes y de tiempo total. El loopback, y la red
    local, siguen permitidos: Ollama en la misma máquina es el caso normal.
    """
    url = base_url.rstrip("/") + "/models"
    pedido = urllib.request.Request(url)
    if api_key:
        pedido.add_header("Authorization", "Bearer " + api_key)
    try:
        if urllib.parse.urlsplit(url).scheme not in ESQUEMAS_PERMITIDOS:
            return []
        abridor = urllib.request.build_opener(_SinRedirecciones)
        with abridor.open(pedido, timeout=timeout_seg) as respuesta:
            crudo = _leer_acotado(respuesta, MAX_BYTES_RESPUESTA, timeout_seg)
        datos = json.loads(crudo.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        exc.close()
        return []
    except Exception:
        return []
    if not isinstance(datos, dict) or not isinstance(datos.get("data"), list):
        return []
    return sorted(
        {
            item["id"]
            for item in datos["data"]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
    )


def fusionar(conocidos: list[str], vivos: list[str]) -> list[BrainModel]:
    """El vivo manda en existencia; sin vivo, vale el catálogo."""
    if vivos:
        return [
            BrainModel(id=mid, enabled=True, status="active", origen="vivo")
            for mid in vivos
        ]
    return [
        BrainModel(id=mid, enabled=True, status="active", origen="catalogo")
        for mid in sorted(set(conocidos))
    ]
