"""Historial deshacible: instantánea git (stash) por turno + restore.

Cubre TODA acción sobre ficheros del repo de trabajo, la haga quien la haga
(nosotros, el vendor o el humano): la instantánea congela el árbol y deshacer
lo restaura. Efectos fuera del disco (red, installs) se registran, no se
revierten: se dice, no se finge.
"""

import subprocess

from multiagentg.infrastructure.git_seguro import endurecer


class OpsError(ValueError):
    """El repo no deja fotografiar o restaurar."""


def _git(repo, *args):
    salido = subprocess.run(
        endurecer(["git", "-C", str(repo), *args]),
        # No input: on Windows a git that inherits a pipe this process is reading
        # waits for that read (`mag acp` reads its own all the time).
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if salido.returncode != 0:
        raise OpsError("git falló: " + (salido.stderr.strip() or " ".join(args)))
    return salido.stdout


def instantanea(repo, mensaje: str = "turno") -> str:
    """Congela el árbol (tracked + untracked). Devuelve id de instantánea."""
    limpio = _git(repo, "status", "--porcelain").strip() == ""
    if limpio:
        raise OpsError("árbol limpio: nada que congelar")
    _git(repo, "stash", "push", "--include-untracked", "-m", f"mag-undo: {mensaje}")
    lista = _git(repo, "stash", "list", "--format=%gd %s")
    for linea in lista.splitlines():
        if "mag-undo: " + mensaje in linea or linea.endswith(mensaje):
            return linea.split()[0]
    entradas = _git(repo, "stash", "list", "--format=%gd").splitlines()
    if not entradas:
        raise OpsError("sin instantánea tras stash")
    return entradas[0].strip()


def captura(repo, mensaje: str = "paso") -> str:
    """Instantánea del árbol ACTUAL, que queda como estaba (P-114).

    Es la misma máquina de `instantanea` —una entrada de stash con nuestro
    prefijo, en la misma pila— usada al revés: en vez de dejar el árbol limpio
    tras la foto, la foto se aplica de inmediato, así que el árbol sigue
    exactamente donde estaba y la instantánea queda guardada. Devuelve el sha
    de la entrada (referencia estable, que no se mueve cuando otra foto entra
    en la pila) o "" si el árbol estaba limpio: un árbol limpio no tiene nada
    que fotografiar, y su estado es HEAD.
    """
    if _git(repo, "status", "--porcelain").strip() == "":
        return ""
    _git(repo, "stash", "push", "--include-untracked", "-m", f"mag-undo: {mensaje}")
    sha = _git(repo, "stash", "list", "--format=%H").splitlines()[0].strip()
    if not sha:
        raise OpsError("sin instantánea tras la captura")
    _git(repo, "stash", "apply", "--index", sha)
    return sha


def restaurar(repo, ref: str = "") -> None:
    """Deja el árbol EXACTAMENTE en la instantánea `ref` ("" = HEAD limpio).

    Es el corazón de `deshacer`, que se queda en esto más el `drop`: primero se
    vuelve a un lienzo limpio (`reset --hard` + `clean -fd`, igual que antes) y
    después se aplica la instantánea con `--index`, que es un merge de tres
    vías: si el árbol era el de su base, el resultado es la instantánea tal
    cual. Con `ref` vacío el estado es HEAD limpio, que es lo que significa no
    tener instantánea. La entrada NO se retira: quien restaura para poder
    rehacer la necesita entera.
    """
    _git(repo, "reset", "--hard", "HEAD")
    _git(repo, "clean", "-fd")
    if ref:
        if ref.startswith("stash@{"):
            try:
                _git(repo, "rev-parse", "--verify", "--quiet", ref)
            except OpsError as exc:
                raise OpsError(f"no existe la instantánea {ref!r}") from exc
        _git(repo, "stash", "apply", "--index", ref)


def lista(repo) -> list:
    """[(id, mensaje)] de instantáneas nuestras, nuevas primero."""
    salida = []
    for linea in _git(repo, "stash", "list", "--format=%gd %s").splitlines():
        if "mag-undo:" in linea:
            partes = linea.split(None, 1)
            salida.append(
                (
                    partes[0],
                    partes[1].split("mag-undo:", 1)[1].strip()
                    if len(partes) > 1
                    else "",
                )
            )
    return salida


def deshacer(repo, ref: str = "stash@{0}") -> str:
    """Restaura la instantánea exacta y la retira de la pila."""
    if not ref.startswith("stash@{"):
        raise OpsError(f"ref no válida: {ref!r}")
    try:
        _git(repo, "rev-parse", "--verify", "--quiet", ref)
    except OpsError as exc:
        raise OpsError(f"no existe la instantánea {ref!r}") from exc
    restaurar(repo, ref)
    _git(repo, "stash", "drop", ref)
    return ref
