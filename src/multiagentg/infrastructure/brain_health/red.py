"""Effective network and TLS configuration of the outbound paths (infrastructure).

The product does not carry a proxy setting of its own: both outbound paths read
the environment. The probe of `mag health` and of model discovery uses urllib
(`sonda._abridor`), and the brains use the LLM transport, whose HTTP client
reads the same variables. That is the whole design — inherited, not invented —
and this module reports it: which variables are visible, which proxies come out
of them for urllib, and which CA bundle a TLS call would use.

Two details that matter for a corporate laptop:

- a proxy URL may carry credentials (`http://user:password@proxy:3128`) and
  printing it would put the password on the terminal, so it is masked;
- a destination that resolves to loopback never goes through the proxy in the
  probe (B-14, `sonda`), and the report says so, because the difference between
  working and failing behind a proxy is exactly that line.
"""

import os
import ssl
import urllib.parse
import urllib.request

#: Proxy variables the outbound paths read, as the environment spells them.
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")

#: Variables that point the TLS trust store somewhere other than the default.
CA_VARS = ("SSL_CERT_FILE", "SSL_CERT_DIR")


def _valor(nombre: str) -> str:
    """The value of that variable, whatever case the environment spells it in.

    An empty value is not a value: `HTTP_PROXY=` names nothing.
    """
    for clave in os.environ:
        if clave.upper() == nombre:
            valor = os.environ[clave]
            if valor:
                return valor
    return ""


def proxies_efectivos() -> dict[str, str]:
    """The proxies urllib resolves from the environment: scheme -> proxy URL.

    It is the same reading the probe's proxy handler makes, so what it says is
    what `mag health` would use.
    """
    return dict(urllib.request.getproxies())


def _oculta(url: str) -> str:
    """The URL with its password replaced by `***`: `user:***@host`.

    A malformed URL is returned as it came: it is a value the user set, and the
    report is not the place to fail over it.
    """
    try:
        partes = urllib.parse.urlsplit(url)
        usuario = partes.username
        contrasena = partes.password
        anfitrion = partes.hostname or ""
        puerto = f":{partes.port}" if partes.port else ""
    except ValueError:
        return url
    if not usuario and not contrasena:
        return url
    return f"{partes.scheme}://{usuario or '***'}:***@{anfitrion}{puerto}"


def _bundle_de_ca() -> str:
    """The CA file a TLS call of the product would use, with its origin.

    `SSL_CERT_FILE` wins, as `ssl.create_default_context` reads it; without it,
    the default store of the interpreter is what verifies.
    """
    puesto = _valor("SSL_CERT_FILE")
    if puesto:
        return f"SSL_CERT_FILE={puesto}"
    puesto = _valor("SSL_CERT_DIR")
    if puesto:
        return f"SSL_CERT_DIR={puesto} (CA bundle directory)"
    rutas = ssl.get_default_verify_paths()
    return f"default store: {rutas.cafile or rutas.openssl_cafile or 'unknown'}"


def lineas() -> list[str]:
    """The report lines of `mag doctor`, one per setting, English, no secrets."""
    salida = ["network and TLS (read from the environment, not set by mag):"]
    vistas = []
    for nombre in PROXY_VARS:
        valor = _valor(nombre)
        vistas.append(f"{nombre}={_oculta(valor)}" if valor else f"{nombre} not set")
    if all(entrada.endswith("not set") for entrada in vistas):
        salida.append("  proxy: none set; outbound requests go direct")
    else:
        salida.append("  proxy: " + ", ".join(vistas))
    # `getproxies` lists NO_PROXY under the key `no`: it is a bypass list, not a
    # proxy, and the line above already says what it contains.
    efectivos = {
        esquema: url
        for esquema, url in proxies_efectivos().items()
        if esquema != "no" and url
    }
    if efectivos:
        pares = ", ".join(
            f"{esquema} -> {_oculta(url)}" for esquema, url in sorted(efectivos.items())
        )
        salida.append(f"  proxies urllib resolves: {pares}")
    salida.append(f"  CA bundle: {_bundle_de_ca()}")
    salida.append(
        "  loopback exclusion: destinations of this machine go direct in the"
        " probe (mag health, model discovery); put a local brain endpoint in"
        " NO_PROXY, the brain transport has no exclusion of its own"
    )
    salida.append("  guide: docs/guides/network-and-tls.md")
    return salida
