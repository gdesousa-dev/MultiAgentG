"""Actualizaciones: local frente al último release de GitHub.

Sin red o sin releases → estado desconocido, nunca bloquea.
"""

import json
import urllib.request

REPO = "gdesousa-dev/MultiAgentG"


def _version_local() -> str:
    try:
        from multiagentg import __version__

        return str(__version__)
    except Exception:
        return "0.0.0"


def _normalizar(version: str) -> tuple:
    partes = []
    for trozo in str(version).lstrip("v").split("."):
        digitos = "".join(c for c in trozo if c.isdigit())
        partes.append(int(digitos) if digitos else 0)
    return tuple(partes)


def comprobar(repo: str = REPO, timeout_seg: int = 15) -> dict[str, object]:
    """{local, remota|None, hay_nueva|False, estado}."""
    local = _version_local()
    pedido = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(pedido, timeout=timeout_seg) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
        remota = str(datos.get("tag_name", "")).lstrip("v")
        if not remota:
            raise ValueError("sin tag_name")
    except Exception:
        return {
            "local": local,
            "remota": None,
            "hay_nueva": False,
            "estado": "desconocido",
        }
    return {
        "local": local,
        "remota": remota,
        "hay_nueva": _normalizar(remota) > _normalizar(local),
        "estado": "ok",
    }
