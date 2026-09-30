"""DiffPort con git real: qué ficheros cambió el PR."""

import subprocess

from multiagentg.application.postpr.puertos import DiffError
from multiagentg.infrastructure.git_seguro import endurecer

_TIMEOUT_SEG = 60


def _motivo(salida: subprocess.CompletedProcess[bytes]) -> str:
    detalle = salida.stderr.decode("utf-8", errors="replace").strip()
    return "git falló (" + str(salida.returncode) + "): " + (detalle or "sin detalle")


class GitDiff:
    def __init__(self, repo: str) -> None:
        self._repo = repo

    def _correr(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                endurecer(["git", "-C", self._repo, *args]),
                capture_output=True,
                check=False,
                timeout=_TIMEOUT_SEG,
            )
        except FileNotFoundError as exc:
            raise DiffError("git no está en PATH: " + str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise DiffError(
                "git tardó más de " + str(_TIMEOUT_SEG) + " s en " + args[0]
            ) from exc

    def _exigir_repo(self) -> None:
        if self._correr(["rev-parse", "--git-dir"]).returncode != 0:
            raise DiffError(self._repo + " no es un repositorio git")

    def _exigir_ref(self, ref: str) -> None:
        # Una ref que empieza por «-» se leería como opción de git: se rechaza
        # antes de pasársela. `^{commit}` exige además que apunte a un commit
        # (una rama o una etiqueta sí; un blob no).
        existe = not ref.startswith("-") and (
            self._correr(
                ["rev-parse", "--verify", "--quiet", ref + "^{commit}"]
            ).returncode
            == 0
        )
        if not existe:
            raise DiffError(
                "la referencia git '" + ref + "' no existe en " + self._repo
            )

    def _sin_commitear(self) -> list[str]:
        salida = self._correr(["status", "--porcelain", "-z", "--untracked-files=all"])
        if salida.returncode != 0:
            raise DiffError(_motivo(salida))
        entradas = salida.stdout.decode("utf-8", errors="replace").split("\0")
        ficheros: list[str] = []
        i = 0
        while i < len(entradas):
            entrada = entradas[i]
            i += 1
            if len(entrada) < 4:
                continue
            # En un renombrado o copia, `-z` añade la ruta de origen como una
            # entrada suelta detrás de la de destino: se salta.
            if "R" in entrada[:2] or "C" in entrada[:2]:
                i += 1
            if entrada[3:] not in ficheros:
                ficheros.append(entrada[3:])
        return ficheros

    def diferencias(self, base: str, head: str) -> list[str]:
        self._exigir_repo()
        if not base and not head:
            return self._sin_commitear()
        if not base:
            raise DiffError("--head necesita --base: sin base no hay con qué comparar")
        if not head:
            raise DiffError("--base necesita un head con el que compararse")
        self._exigir_ref(base)
        self._exigir_ref(head)
        salida = self._correr(["diff", "--name-only", "-z", base + "..." + head, "--"])
        if salida.returncode != 0:
            raise DiffError(_motivo(salida))
        texto = salida.stdout.decode("utf-8", errors="replace")
        return [ruta for ruta in texto.split("\0") if ruta]
