"""A qué destinos sale la sonda de cerebros y si puede llevar la clave (infrastructure).

La `base_url` la escribe el usuario (o la interfaz, o quien tenga el token) y hay
dos puertas de entrada que salen a ella: `mag health` (la sonda) y la lista de
modelos del descubrimiento (`brain_discovery.vivo`, que también pasa por la
sonda). Las dos protecciones de P-055 viven aquí, junto a la sonda que las
aplica, para que valgan para las dos puertas (P-083):

- no se sale a direcciones de enlace local: en la nube, 169.254.169.254 es el
  servicio de metadatos, que entrega credenciales a quien le pregunta desde
  dentro de la máquina;
- la clave no viaja por http sin cifrar a un host que no es de la red propia.

El loopback y las redes privadas siguen permitidos: Ollama en esta máquina, o en
otra del LAN por http, es el caso normal.
"""

import ipaddress
import socket
import urllib.parse

Direccion = ipaddress.IPv4Address | ipaddress.IPv6Address

# Direcciones a las que nunca se sale: el enlace local IPv4 (los metadatos de la
# nube), el enlace local IPv6 y la dirección de metadatos de AWS por IPv6.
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


def direcciones(url: str) -> list[Direccion]:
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
    encontradas: list[Direccion] = []
    for cruda in crudas:
        try:
            ip = ipaddress.ip_address(cruda.split("%")[0])
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        encontradas.append(ip)
    return encontradas


def bloqueo_de(destinos: list[Direccion]) -> str:
    """Por qué no se sale a estas direcciones ('' si se puede)."""
    for ip in destinos:
        if any(ip in red for red in _ENLACE_LOCAL):
            return (
                f"destino no permitido: {ip} es una dirección de enlace local "
                "(en la nube, el servicio de metadatos). Usa la dirección del "
                "servidor de modelos, en esta máquina o en tu red."
            )
    return ""


def motivo_de_bloqueo(base_url: str) -> str:
    """Por qué no se consulta este destino ('' si se puede).

    Basta con que una de las direcciones a las que resuelve el host sea de enlace
    local. Límite conocido: un nombre cuyo DNS cambie de respuesta entre esta
    comprobación y la conexión (DNS rebinding) sigue pasando. No filtra datos
    (la respuesta solo se usa si es una lista de modelos y el resto se descarta),
    pero deja lanzar una petición GET a ciegas.
    """
    return bloqueo_de(direcciones(base_url))


def clave_iria_en_claro(base_url: str, destinos: list[Direccion]) -> bool:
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
    return esquema == "http" and any(ip.is_global for ip in destinos)


def aviso_clave_en_claro(base_url: str, api_key: str) -> str:
    """Texto para el usuario si la sonda retiene la clave por ir en claro ('' si no)."""
    if not api_key:
        return ""
    if not clave_iria_en_claro(base_url, direcciones(base_url)):
        return ""
    return (
        "La clave no se envió al consultar los modelos: "
        + base_url
        + " usa http sin cifrar y "
        + str(urllib.parse.urlsplit(base_url).hostname)
        + " no es de tu red local, así que cualquiera en el camino la leería. "
        "Usa https. Si sigues con esta URL, la clave también viajará sin cifrar "
        "cada vez que se use este cerebro."
    )
