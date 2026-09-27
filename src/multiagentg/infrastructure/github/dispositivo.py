"""GitHub sin backend: OAuth device flow (el usuario autoriza en github.com).

Requiere una OAuth App registrada (gratis): su client_id va en
MAG_GITHUB_CLIENT_ID o por parámetro. El token resultante se guarda
en la bóveda, nunca en disco en claro.
"""

import json
import time
import urllib.request


class GitHubError(ValueError):
    """Fallo del flow (red, denegado, caducado)."""


def _post(url: str, datos: dict, token: str = "") -> dict:
    cuerpo = json.dumps(datos).encode()
    cabeceras = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    pedido = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method="POST")
    try:
        with urllib.request.urlopen(pedido, timeout=30) as respuesta:
            cargado = json.loads(respuesta.read().decode("utf-8"))
    except Exception as exc:
        raise GitHubError(f"GitHub no respondió: {exc}") from exc
    if not isinstance(cargado, dict):
        raise GitHubError("respuesta inesperada de GitHub")
    return cargado


def iniciar(client_id: str, scope: str = "repo") -> dict[str, object]:
    """Paso 1: devuelve user_code + verification_uri para mostrar al humano."""
    datos = _post(
        "https://github.com/login/device/code",
        {"client_id": client_id, "scope": scope},
    )
    for clave in ("device_code", "user_code", "verification_uri"):
        if not datos.get(clave):
            raise GitHubError(f"device flow sin {clave}")
    return {
        "device_code": datos["device_code"],
        "user_code": datos["user_code"],
        "verification_uri": datos["verification_uri"],
        "interval": int(datos.get("interval", 5)),
    }


def sondear(client_id: str, device_code: str, intervalo: int = 5) -> str | None:
    """Paso 2: token si ya autorizó, None si sigue pendiente."""
    datos = _post(
        "https://github.com/login/oauth/access_token",
        {
            "client_id": client_id,
            "device_code": device_code,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
    )
    if datos.get("access_token"):
        return str(datos["access_token"])
    error = str(datos.get("error", ""))
    if error in ("authorization_pending", "slow_down"):
        if error == "slow_down":
            time.sleep(intervalo + 5)
        return None
    raise GitHubError(f"device flow: {error or 'sin token'}")


def quien_soy(token: str) -> str:
    """Login asociado al token (prueba que sirve)."""
    pedido = urllib.request.Request(
        "https://api.github.com/user", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(pedido, timeout=30) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
    except Exception as exc:
        raise GitHubError(f"api.github.com no respondió: {exc}") from exc
    login = datos.get("login", "") if isinstance(datos, dict) else ""
    if not login:
        raise GitHubError("token sin login")
    return str(login)
