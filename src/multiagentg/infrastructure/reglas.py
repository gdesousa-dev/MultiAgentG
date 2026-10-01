"""Reglas por ruta: AGENTS.md y .mag/reglas/*.md desde la base hacia arriba."""

from pathlib import Path

from multiagentg.infrastructure.git_seguro import endurecer

MAX_NIVELES = 10


def _techo_git(base: Path):
    import subprocess

    try:
        salido = subprocess.run(
            endurecer(["git", "-C", str(base), "rev-parse", "--show-toplevel"]),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    if salido.returncode != 0:
        return None
    return Path(salido.stdout.strip()).resolve()


def descubrir(base) -> list:
    """[(ruta, texto)] de la base hacia arriba, sin salir del repo.

    Fuera de un repo git, solo la base: subir hasta la raíz tragaria
    ficheros ajenos al proyecto (y al prompt).
    """
    actual = Path(base).resolve()
    techo = _techo_git(actual)
    if techo is None:
        techo = actual
    halladas = []
    for _n in range(MAX_NIVELES):
        candidatas = [
            actual / "AGENTS.md",
            *(
                sorted((actual / ".mag" / "reglas").glob("*.md"))
                if (actual / ".mag" / "reglas").is_dir()
                else []
            ),
        ]
        for ruta in candidatas:
            try:
                if ruta.is_file():
                    halladas.append((str(ruta), ruta.read_text(encoding="utf-8")))
            except OSError:
                continue
        padre = actual.parent
        if padre == actual:
            break
        if techo is not None and (
            actual == techo or not str(actual).startswith(str(techo))
        ):
            break
        actual = padre
    return halladas


def contexto(base) -> str:
    """Cabecera de reglas para anteponer al prompt (vacía si no hay)."""
    partes = []
    for ruta, texto in descubrir(base):
        partes.append(f"--- regla {ruta} ---\n{texto.strip()}")
    if not partes:
        return ""
    return "Reglas del proyecto:\n" + "\n".join(partes) + "\n\n"
