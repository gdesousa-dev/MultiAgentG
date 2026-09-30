"""De dónde salen los modelos: catálogo offline y lista viva del servidor."""

from multiagentg.domain.brain import BrainModel
from multiagentg.infrastructure.brain_health import SondaHttp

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


def vivo(base_url: str, api_key: str = "", timeout_seg: int = 10) -> list[str]:
    """Ids que sirve el servidor en /v1/models ([] si no responde).

    No tiene camino propio: es la sonda de `mag health` (`SondaHttp`) con la
    salida reducida a la lista de ids (P-071), así que hereda sus límites. La
    base_url la escribe el usuario (o la UI) y la petición se acota para que no
    sirva de palanca contra otros destinos (P-033): solo http y https, ningún
    redirect se sigue (la cabecera Authorization iría al destino, sea de quien
    sea), la respuesta tiene tope de bytes y de tiempo total. El loopback, y la
    red local, siguen permitidos: Ollama en la misma máquina es el caso normal.
    Cualquier fallo (servidor caído, código HTTP, cuerpo que no es una lista de
    modelos) da []; quien necesite saber cuál usa `SondaHttp().probar`.
    """
    return list(SondaHttp().probar(base_url, api_key or None, timeout_seg).modelos)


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
