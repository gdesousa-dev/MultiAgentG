"""TasksPort con ficheros: TODOs, estado e Issues (gh solo si está)."""

import re
import shutil
import subprocess
from pathlib import Path

_ESTADO = ("PROBLEMAS.md", "TODO.md", "HANDOFF.md")
_ENCABEZADO = re.compile(r"^##\s+(P-\d+.*|TODO.*|.*en curso.*)\s*$", re.IGNORECASE)
_MAX_ITEMS = 20


class EscanerTareas:
    def __init__(self, repo: str) -> None:
        self._repo = Path(repo)

    def _de_estado(self) -> list[str]:
        items: list[str] = []
        for nombre in _ESTADO:
            ruta = self._repo / nombre
            if not ruta.is_file():
                continue
            try:
                texto = ruta.read_text(encoding="utf-8")
            except OSError:
                continue
            for linea in texto.splitlines():
                if _ENCABEZADO.match(linea.strip()) and len(items) < _MAX_ITEMS:
                    items.append(nombre + ": " + linea.strip("# ").strip())
        return items

    def _de_gh(self) -> list[str]:
        if shutil.which("gh") is None:
            return ["aviso: sin gh en PATH, Issues no revisados"]
        salido = subprocess.run(
            ["gh", "issue", "list", "--state", "open", "--limit", "20"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            cwd=str(self._repo),
        )
        if salido.returncode != 0:
            return ["aviso: gh fallo, Issues no revisados"]
        return [
            "issue: " + linea.strip()
            for linea in salido.stdout.splitlines()
            if linea.strip()
        ][:_MAX_ITEMS]

    def pendientes(self, extra: str) -> list[str]:
        items = self._de_estado() + self._de_gh()
        if extra:
            items.append("extra: " + extra)
        return items
