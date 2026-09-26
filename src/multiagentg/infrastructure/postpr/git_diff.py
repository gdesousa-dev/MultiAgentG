"""DiffPort con git real: qué ficheros cambió el PR."""

import subprocess


class GitDiff:
    def __init__(self, repo: str) -> None:
        self._repo = repo

    def _correr(self, args: list[str]) -> str:
        salido = subprocess.run(
            ["git", "-C", self._repo, *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return salido.stdout if salido.returncode == 0 else ""

    def diferencias(self, base: str, head: str) -> list[str]:
        if head:
            salida = self._correr(["diff", "--name-only", base + "..." + head])
            return [linea.strip() for linea in salida.splitlines() if linea.strip()]
        ficheros: list[str] = []
        for linea in self._correr(["status", "--porcelain"]).splitlines():
            ruta = linea[3:].strip().strip('"')
            if ruta and ruta not in ficheros:
                ficheros.append(ruta)
        return ficheros
