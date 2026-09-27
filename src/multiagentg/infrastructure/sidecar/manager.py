"""Sidecar: hijo gestionado (start, ready, stop). Patrón de ExternalAgent, motor propio."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Handle:
    escuchando_en: tuple[str, int]


class Sidecar:
    """Lanza un hijo, espera su ready por sondeo y lo mata al cerrar."""

    def __init__(self, comando, env, lanzar=None, sondear=None) -> None:
        self._comando = list(comando)
        self._env = dict(env)
        self._lanzar = lanzar or _lanzar_real
        self._sondear = sondear or _sondear_real
        self._proceso = None
        self._donde = None

    def start(self, host: str, puerto: int, espera_seg: int = 120) -> Handle:
        import time

        self._proceso = self._lanzar(self._comando, self._env)
        self._donde = (host, puerto)
        url = f"http://{host}:{puerto}/api/server_info"
        limite = max(1, espera_seg // 2)
        for _n in range(limite):
            if self._sondear(url):
                return Handle(escuchando_en=self._donde)
            time.sleep(2)
        self.stop()
        raise TimeoutError(f"sidecar sin ready en {espera_seg}s: {url}")

    def stop(self) -> None:
        import contextlib

        proceso, self._proceso = self._proceso, None
        if proceso is None:
            return
        try:
            proceso.terminate()
            proceso.wait(timeout=10)
        except Exception:
            with contextlib.suppress(Exception):
                proceso.kill()


def _opciones_ventana(subprocess):
    import os

    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _lanzar_real(comando, env):
    import subprocess

    from multiagentg.infrastructure.shell_env import entorno_hijo

    return subprocess.Popen(
        list(comando),
        env=entorno_hijo(env),
        **_opciones_ventana(subprocess),
    )


def _sondear_real(url: str) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=3) as respuesta:
            return respuesta.status == 200
    except Exception:
        return False
