"""CheckPort con procesos reales: ejecuta, acota tiempo y redacta secretos."""

import os
import re
import subprocess

_PATRONES = (
    re.compile(r"MAG_AUTH_TOKEN=\S+"),
    re.compile(r"(?i)\b(token|bearer)\s+\S+"),
)


def redactar(salida: str) -> str:
    """Quita de la salida cualquier secreto conocido antes de mostrarla."""
    limpia = salida
    valor = os.environ.get("MAG_AUTH_TOKEN")
    if valor:
        limpia = limpia.replace(valor, "[redactado]")
    for patron in _PATRONES:
        limpia = patron.sub("[redactado]", limpia)
    return limpia


class ProcesoChecks:
    def __init__(
        self, timeout_seg: int = 120, cwd: str = "", env: dict[str, str] | None = None
    ) -> None:
        self._timeout = timeout_seg
        self._cwd = cwd or None
        self._env = env

    def ejecutar(self, nombre: str, comando: list[str]) -> tuple[bool, str]:
        try:
            salido = subprocess.run(
                comando,
                capture_output=True,
                text=True,
                check=False,
                timeout=self._timeout,
                cwd=self._cwd,
                env=self._env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return (False, redactar("check " + nombre + " sin ejecutar: " + str(exc)))
        salida = redactar((salido.stdout or "") + (salido.stderr or ""))
        return (salido.returncode == 0, salida.strip() or "(sin salida)")
