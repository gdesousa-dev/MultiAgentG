"""EntornoAgentes con el sistema real: el PATH y procesos sin shell."""

import os
import re
import shutil
import subprocess
import urllib.request
from collections.abc import Sequence

from multiagentg.application.agent_install import TIMEOUT_CONSULTA_SEG, Salida

#: Variables de las que no se imprime el valor aunque el gestor lo repita.
_NOMBRE_SENSIBLE = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.I)
_MIN_LARGO_SECRETO = 8

#: Lo de `MAG_` (token del servidor, claves de cerebros) no es asunto de npm ni de
#: uv, y sus scripts de instalación son código de terceros: no lo reciben.
_PREFIJO_PRIVADO = "MAG_"


def entorno_del_gestor() -> dict[str, str]:
    """El entorno del proceso, sin las variables privadas de MultiAgentG."""
    return {
        nombre: valor
        for nombre, valor in os.environ.items()
        if not nombre.upper().startswith(_PREFIJO_PRIVADO)
    }


def redactar(texto: str) -> str:
    """Quita de la salida el valor de cualquier variable que parezca un secreto."""
    for nombre, valor in os.environ.items():
        if len(valor) >= _MIN_LARGO_SECRETO and _NOMBRE_SENSIBLE.search(nombre):
            texto = texto.replace(valor, "[redactado]")
    return texto


class EntornoLocal:
    """Busca en el PATH y lanza procesos con una lista de argumentos (sin shell)."""

    def localizar(self, ejecutable: str) -> str | None:
        return shutil.which(ejecutable)

    def ejecutar(self, comando: Sequence[str], timeout_seg: int) -> Salida:
        try:
            proceso = subprocess.run(
                list(comando),
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
                timeout=timeout_seg,
                stdin=subprocess.DEVNULL,
                env=entorno_del_gestor(),
            )
        except subprocess.TimeoutExpired:
            return Salida(124, f"{comando[0]} superó {timeout_seg} s y se detuvo")
        except OSError as exc:
            return Salida(127, f"no se pudo ejecutar {comando[0]}: {exc}")
        return Salida(
            proceso.returncode,
            redactar((proceso.stdout or "") + (proceso.stderr or "")),
        )

    def integridad_publicada(self, paquete: str, version: str) -> Salida:
        """El JSON que PyPI publica de esa versión, de donde sale el sha256.

        `uv tool install` no tiene `--hash` ni suborden que enseñe el hash de una
        versión, así que el digest se lee de aquí antes de instalar (ADR-0073).
        """
        url = f"https://pypi.org/pypi/{paquete}/{version}/json"
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT_CONSULTA_SEG) as respuesta:
                return Salida(0, respuesta.read().decode("utf-8", "replace"))
        except Exception as exc:  # red, 404, DNS, tiempo: nada se instala
            return Salida(1, f"no se pudo leer PyPI para {paquete}: {exc}")
