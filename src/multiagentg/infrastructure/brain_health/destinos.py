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

Lo que sale a la web en nombre del agente es otra cosa (P-117) y tiene su propia
restricción, `motivo_de_bloqueo_web`: esa solo sale a direcciones públicas. It
refuses this machine, the link, the metadata services, the private, carrier-grade
NAT and unique-local networks and every other address that is not public; only the
user's own list (`domain.private_destinations`) opens one. No es un segundo sitio
donde se decida a qué se sale, porque dos validaciones de destinos acaban diciendo
cosas distintas sobre la misma dirección.
"""

import ipaddress
import re
import socket
import urllib.parse
import urllib.request

from multiagentg.domain.private_destinations import (
    NOTHING,
    PrivateDestinations,
    normal_name,
)

Direccion = ipaddress.IPv4Address | ipaddress.IPv6Address

# Direcciones a las que nunca se sale: el enlace local IPv4 (los metadatos de la
# nube), el enlace local IPv6 y la dirección de metadatos de AWS por IPv6.
_ENLACE_LOCAL = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fd00:ec2::254/128"),
)

# Direcciones de esta máquina. La sonda de cerebros las NECESITA: Ollama en el
# loopback, `mag health` contra un servidor local, es el caso normal del producto.
# Una herramienta que sale a la web en nombre del agente, no: lo que escucha en el
# loopback habla con quien está sentado en la máquina, y el puerto que tiene
# abierto otra aplicación —la base de datos del proyecto— no es la web.
_LOOPBACK = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)

# The "unspecified" addresses: on Linux and macOS a connection to them reaches
# this machine, so for the web they are the loopback.
_SIN_ESPECIFICAR = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("::/128"),
)

#: Metadata services outside the link-local range: each hands out what the machine
#: may do to whoever asks from inside it.
_METADATOS = (
    ipaddress.ip_network("100.100.100.200/32"),
    ipaddress.ip_network("168.63.129.16/32"),
    ipaddress.ip_network("192.0.0.192/32"),
    ipaddress.ip_network("fd20:ce::254/128"),
)

#: What nobody goes out to, the brain probe included.
_NUNCA = (*_ENLACE_LOCAL, *_METADATOS)

#: Where the user's list opens only what it names by address: a name or a wide
#: network does not reach them.
_SENSIBLES = (*_NUNCA, *_LOOPBACK, *_SIN_ESPECIFICAR)

#: The only block of IPv6 whose addresses are public.
_UNICAST_GLOBAL = ipaddress.ip_network("2000::/3")

#: The names that are a known address without a resolver saying so.
_METADATA_NAMES = frozenset({"metadata.google.internal"})

#: One part of an IPv4 address as `inet_aton` reads it: hexadecimal or digits.
_PARTE = re.compile(r"0x[0-9a-f]*|[0-9]+")


def _resolver(host: str, puerto: int) -> list[str]:
    """Las direcciones IP a las que resuelve `host`: lo mismo que usará la conexión.

    Es la costura que los tests sustituyen para probar nombres sin DNS.
    """
    return [
        str(info[4][0])
        for info in socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)
    ]


def _anfitrion(netloc: str) -> str:
    """The host `urllib` connects to, worked out the way it works it out.

    `netloc` is `Request.host`, already percent-decoded, and the port is split off
    as `http.client` does it. `urlsplit(url).hostname` is not that host: it keeps
    the percent escapes, and its `port` refuses one such as `+80` that
    `http.client` reads. Read that way, the gate saw a name that resolves to
    nothing, let it through, and the request reached this machine.
    """
    anfitrion = netloc.rpartition("@")[2]
    if anfitrion.rfind(":") > anfitrion.rfind("]"):
        anfitrion = anfitrion[: anfitrion.rfind(":")]
    return anfitrion.removeprefix("[").removesuffix("]")


def respuestas(url: str) -> list[str]:
    """What the resolver answers for the host of `url` ([] when it does not
    resolve), as it came: what a connection can be opened to."""
    try:
        peticion = urllib.request.Request(url)
        host = _anfitrion(peticion.host or "")
        if not host:
            return []
        # The port of the address changes nothing in which addresses a host has,
        # and one that is written oddly must not stop the host from being resolved.
        return _resolver(host, 443 if peticion.type == "https" else 80)
    except OSError, ValueError, UnicodeError:
        return []


def direcciones(url: str) -> list[Direccion]:
    """Las direcciones a las que apunta el host de `url` ([] si no resuelve).

    Se resuelve el host y no se mira el texto de la URL: un nombre puede apuntar
    a una dirección de enlace local, y una dirección puede escribirse de formas
    que no parecen una IP (`http://2852039166` es 169.254.169.254). Una dirección
    IPv4 incrustada en IPv6 (`::ffff:169.254.169.254`) cuenta como la IPv4
    (`direcciones_de`).
    """
    return direcciones_de(respuestas(url))


#: Prefixes whose last 32 bits are the IPv4 address reached: NAT64 (the well-known
#: one and the local-use block) and the IPv4-translated form.
_CON_IPV4_AL_FINAL = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
    ipaddress.ip_network("::ffff:0:0:0/96"),
)
#: What precedes the IPv4 address in an ISATAP interface identifier, whatever the
#: prefix of the address is.
_ISATAP = (0x00005EFE, 0x02005EFE)


def _como_se_juzga(ip: ipaddress.IPv6Address) -> list[Direccion]:
    """What the gate judges of an IPv6 address: the IPv4 address it carries in its
    place, or the address itself when it carries none."""
    if ip.ipv4_mapped is not None:
        return [ip.ipv4_mapped]
    valor = int(ip)
    final = ipaddress.IPv4Address(valor & 0xFFFFFFFF)
    juzgadas: list[Direccion] = []
    if ip.sixtofour is not None:
        juzgadas.append(ip.sixtofour)
    # The compatible form is `::a.b.c.d`; `::` and `::1` are addresses of their own.
    elif any(ip in red for red in _CON_IPV4_AL_FINAL) or 1 < valor < 2**32:
        juzgadas.append(final)
    if (valor >> 32) & 0xFFFFFFFF in _ISATAP:
        # An ISATAP address also is where its prefix says: `fe80::` is link-local.
        juzgadas += [ip, final]
    return juzgadas or [ip]


def direcciones_de(crudas: list[str]) -> list[Direccion]:
    """The addresses a resolver answered, as the gate judges them: an IPv6 form
    that carries an IPv4 address counts as that IPv4 address. What is not an
    address is left out."""
    encontradas: list[Direccion] = []
    for cruda in crudas:
        try:
            ip = ipaddress.ip_address(cruda.split("%")[0])
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv6Address):
            encontradas += _como_se_juzga(ip)
        else:
            encontradas.append(ip)
    return encontradas


def _frase(ip: Direccion) -> str:
    """El porqué de una dirección vetada, con su dirección."""
    if any(ip in red for red in (*_LOOPBACK, *_SIN_ESPECIFICAR)):
        return (
            f"{ip} es una dirección de esta máquina (loopback): la herramienta web "
            "del agente no sale a los servicios de esta máquina"
        )
    return (
        f"{ip} es una dirección de enlace local (en la nube, el servicio de "
        "metadatos): no se sale a ella"
    )


def bloqueo_de(destinos: list[Direccion], *, redes: tuple = _NUNCA) -> str:
    """Por qué no se sale a estas direcciones ('' si se puede).

    `redes` es la lista de redes vetadas. La de por defecto es la de la sonda de
    cerebros, que sale al loopback y al LAN sin problemas; lo que sale a la web
    en nombre del agente se juzga en `bloqueo_web` (P-117).
    """
    for ip in destinos:
        if any(ip in red for red in redes):
            return f"destino no permitido: {_frase(ip)}"
    return ""


def motivo_de_bloqueo(base_url: str) -> str:
    """Por qué no se consulta este destino ('' si se puede).

    Basta con que una de las direcciones a las que resuelve el host sea de enlace
    local. It only judges: a caller that then resolves the name again to connect
    is open to a DNS that answers differently (rebinding). The brain probe is not
    (`sonda` connects to the very answers it judged).
    """
    return bloqueo_de(direcciones(base_url))


def es_loopback(destinos: list[Direccion]) -> bool:
    """True if any of these addresses is this machine (loopback).

    It is not a ban on going out —the probe needs loopback— but the proxy
    exclusion (B-14): a request to this machine is sent direct, never through a
    proxy from the environment. The decision is made by the RESOLUTION, not by
    the text of the URL, so a name that points at 127.0.0.1 is excluded like
    the address written out is.
    """
    return any(ip in red for ip in destinos for red in _LOOPBACK)


def _es_publica(ip: Direccion) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        return ip in _UNICAST_GLOBAL and ip.is_global
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _frase_web(ip: Direccion) -> str:
    """Why the web surface refuses `ip`, and how its user opens it."""
    if any(ip in red for red in (*_LOOPBACK, *_SIN_ESPECIFICAR)):
        porque = _frase(ip)
    elif any(ip in red for red in _NUNCA):
        porque = f"{ip} es de enlace local o de un servicio de metadatos"
    else:
        porque = (
            f"{ip} no es una dirección pública (red privada, CGNAT, ULA o reservada)"
        )
    return (
        f"{porque}. Solo tú puedes permitirlo, en [web] private_destinations del "
        "prefs.toml de tu carpeta de estado"
    )


def bloqueo_web(
    destinos: list[Direccion],
    host: str = "",
    allowed: PrivateDestinations = NOTHING,
) -> str:
    """Why the agent does not go to these addresses of `host` ('' when it does),
    for the gate of before a request and for the connection itself. One refused
    address refuses them all."""
    for ip in destinos:
        sensible = next((red for red in _SENSIBLES if ip in red), None)
        if sensible is None and _es_publica(ip):
            continue
        if not allowed.allows(ip, host, sensitive=sensible):
            return f"destino no permitido: {_frase_web(ip)}"
    return ""


def _como_inet_aton(nombre: str, *, octal: bool) -> str | None:
    """The IPv4 address `nombre` writes in one to four parts, or None."""
    partes = nombre.split(".")
    if len(partes) > 4 or not all(_PARTE.fullmatch(parte) for parte in partes):
        return None
    valores = []
    for parte in partes:
        if parte.startswith("0x"):
            valores.append(int(parte[2:] or "0", 16))
        elif octal and len(parte) > 1 and parte.startswith("0"):
            if set(parte) - set("01234567"):
                return None
            valores.append(int(parte, 8))
        else:
            valores.append(int(parte))
    *primeras, ultima = valores
    libres = 4 - len(primeras)
    if any(valor > 255 for valor in primeras) or ultima >= 256**libres:
        return None
    octetos = bytes(primeras) + ultima.to_bytes(libres, "big")
    return str(ipaddress.IPv4Address(octetos))


def direcciones_escritas(host: str) -> list[Direccion]:
    """What the text of a host says it is, whatever this machine's resolver reads:
    an address in any base, this machine by its name or a metadata service by its
    own. A proxy would read it even where nothing here resolves it."""
    nombre = normal_name(host)
    if nombre == "localhost" or nombre.endswith(".localhost"):
        return direcciones_de(["127.0.0.1"])
    if nombre in _METADATA_NAMES:
        return direcciones_de(["169.254.169.254"])
    leidas = [_como_inet_aton(nombre, octal=octal) for octal in (True, False)]
    return direcciones_de([nombre, *(leida for leida in leidas if leida)])


def motivo_de_bloqueo_web(url: str, allowed: PrivateDestinations = NOTHING) -> str:
    """Por qué el agente no sale a esta URL ('' si se puede).

    Solo se sale a direcciones públicas, salvo lo que `allowed`, la lista del
    propio usuario, abra (P-117). Se resuelve el host, así que un nombre que
    apunte al loopback se veta igual que la dirección escrita, and the text is
    read too (`direcciones_escritas`). A name that does not resolve here and
    writes no address passes: what the connection then resolves is checked again
    (`web.guarded`).
    """
    try:
        host = _anfitrion(urllib.request.Request(url).host or "")
    except ValueError:
        host = ""
    return bloqueo_web([*direcciones(url), *direcciones_escritas(host)], host, allowed)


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
