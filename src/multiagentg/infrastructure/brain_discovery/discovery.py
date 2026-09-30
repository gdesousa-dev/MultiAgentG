"""De dónde salen los modelos: catálogo offline y lista viva del servidor."""

import ipaddress
import json
import socket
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

# Direcciones a las que el descubrimiento nunca sale (P-055): el enlace local
# IPv4 (en la nube, 169.254.169.254 es el servicio de metadatos, que entrega
# credenciales a quien le pregunta desde dentro de la máquina), el enlace local
# IPv6 y la dirección de metadatos de AWS por IPv6. El loopback y las redes
# privadas siguen permitidos: Ollama en esta máquina o en el LAN es el caso normal.
_ENLACE_LOCAL = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fd00:ec2::254/128"),
)


def _resolver(host: str, puerto: int) -> list[str]:
    """Las direcciones IP a las que resuelve `host`: lo mismo que usará la conexión.

    Es la costura que los tests sustituyen para probar nombres sin DNS.
    """
    return [
        str(info[4][0])
        for info in socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)
    ]


def _direcciones(url: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Las direcciones a las que apunta el host de `url` ([] si no resuelve).

    Se resuelve el host y no se mira el texto de la URL: un nombre puede apuntar
    a una dirección de enlace local, y una dirección puede escribirse de formas
    que no parecen una IP (`http://2852039166` es 169.254.169.254). Una dirección
    IPv4 incrustada en IPv6 (`::ffff:169.254.169.254`) cuenta como la IPv4.
    """
    try:
        partes = urllib.parse.urlsplit(url)
        host = partes.hostname
        if not host:
            return []
        puerto = partes.port or (443 if partes.scheme == "https" else 80)
        crudas = _resolver(host, puerto)
    except OSError, ValueError, UnicodeError:
        return []
    direcciones: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for cruda in crudas:
        try:
            ip = ipaddress.ip_address(cruda.split("%")[0])
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        direcciones.append(ip)
    return direcciones


def _bloqueo(direcciones: list[ipaddress.IPv4Address | ipaddress.IPv6Address]) -> str:
    for ip in direcciones:
        if any(ip in red for red in _ENLACE_LOCAL):
            return (
                f"destino no permitido: {ip} es una dirección de enlace local "
                "(en la nube, el servicio de metadatos). Usa la dirección del "
                "servidor de modelos, en esta máquina o en tu red."
            )
    return ""


def motivo_de_bloqueo(base_url: str) -> str:
    """Por qué el descubrimiento no consulta este destino ('' si puede).

    Basta con que una de las direcciones a las que resuelve el host sea de enlace
    local. Límite conocido: un nombre cuyo DNS cambie de respuesta entre esta
    comprobación y la conexión (DNS rebinding) sigue pasando. No filtra datos
    (la respuesta solo se usa si es una lista de modelos y el resto se descarta),
    pero deja lanzar una petición GET a ciegas.
    """
    return _bloqueo(_direcciones(base_url))


def _clave_en_claro_a_host_publico(
    base_url: str, direcciones: list[ipaddress.IPv4Address | ipaddress.IPv6Address]
) -> bool:
    """True si una clave enviada a `base_url` viajaría sin cifrar por internet.

    Con `http://` la clave va en claro por todo el camino. Hacia esta máquina o
    hacia una red propia (LAN, loopback, redes superpuestas como Tailscale: nada
    de eso es una dirección global) es el caso normal de Ollama y no se toca;
    basta una dirección global entre las del host para que cuente como público.
    Un nombre que no resuelve no es nada: la conexión fallará sola.
    """
    try:
        esquema = urllib.parse.urlsplit(base_url).scheme
    except ValueError:
        return False
    return esquema == "http" and any(ip.is_global for ip in direcciones)


def aviso_clave_en_claro(base_url: str, api_key: str) -> str:
    """Texto para el usuario si `vivo` retiene la clave por ir en claro ('' si no)."""
    if not api_key:
        return ""
    if not _clave_en_claro_a_host_publico(base_url, _direcciones(base_url)):
        return ""
    return (
        "La clave no se envió al descubrir los modelos: "
        + base_url
        + " usa http sin cifrar y "
        + str(urllib.parse.urlsplit(base_url).hostname)
        + " no es de tu red local, así que cualquiera en el camino la leería. "
        "Usa https. Si sigues con esta URL, la clave también viajará sin cifrar "
        "cada vez que se use este cerebro."
    )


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
    respuesta tiene tope de bytes y de tiempo total. No se sale a direcciones de
    enlace local (metadatos de la nube: `motivo_de_bloqueo`) y la clave no se
    envía por http sin cifrar a un host público (`aviso_clave_en_claro`). El
    loopback, y la red local, siguen permitidos: Ollama en la misma máquina, o en
    otra del LAN por http, es el caso normal.
    """
    url = base_url.rstrip("/") + "/models"
    pedido = urllib.request.Request(url)
    try:
        if urllib.parse.urlsplit(url).scheme not in ESQUEMAS_PERMITIDOS:
            return []
        direcciones = _direcciones(url)
        if _bloqueo(direcciones):
            return []
        if api_key and not _clave_en_claro_a_host_publico(url, direcciones):
            pedido.add_header("Authorization", "Bearer " + api_key)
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
