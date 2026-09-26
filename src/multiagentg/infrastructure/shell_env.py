"""Entorno para procesos hijos: PATH de usuario incluido (Windows)."""

import os


def entorno_hijo(extra: dict) -> dict:
    """Copia del entorno + extras, con el PATH de usuario fusionado."""
    env = dict(os.environ)
    for clave, valor in _path_usuario().items():
        if clave not in env:
            env[clave] = valor
        elif clave.upper() == "PATH" and valor not in env[clave]:
            env[clave] = env[clave] + os.pathsep + valor
    env.update({str(k): str(v) for k, v in dict(extra).items()})
    return env


def _path_usuario() -> dict:
    if os.name != "nt":
        return {}
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as clave_reg:
            valor, _tipo = winreg.QueryValueEx(clave_reg, "Path")
    except OSError:
        return {}
    if not isinstance(valor, str) or not valor:
        return {}
    return {"Path": valor}
