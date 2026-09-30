"""Limpiar el estado local de MultiAgentG (`mag uninstall` sin agente).

Borra de verdad, pero con tres cuidados: solo lo que hay dentro del directorio de
estado, nunca un directorio que no sea «de mag» por su sitio (la raíz, la carpeta
personal y sus ancestros, un repositorio git) y nunca mientras haya una instancia
activa. Y siempre después de enseñar qué se borra y de que alguien lo confirme.
"""

import contextlib
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from multiagentg.application.agent_install import InstallResult
from multiagentg.infrastructure import doctor

#: Lo que el siguiente arranque vuelve a crear: es lo único que borra sin `--purge`.
#: El resto (sesiones, conversaciones, ajustes, secretos) es del usuario.
REGENERABLE = ("mag.lock", ".write-probe", "logs")


@dataclass(frozen=True, slots=True)
class PlanBorrado:
    """Lo que se va a borrar, para enseñarlo y confirmarlo antes."""

    directorio: Path
    entradas: tuple[Path, ...]
    purge: bool


ConfirmarBorrado = Callable[[PlanBorrado], bool]


def directorio_intocable(ruta: Path) -> str | None:
    """Por qué este directorio no se debe borrar, o `None` si puede ser un estado.

    Un `MULTIAGENTG_HOME` mal puesto (la raíz, la carpeta personal, un proyecto)
    no puede convertir `mag uninstall --purge` en un borrado de lo que no es suyo.
    """
    resuelta = ruta.expanduser().resolve()
    casa = Path.home().resolve()
    if resuelta == Path(resuelta.anchor):
        return "es la raíz del disco"
    if resuelta == casa or resuelta in casa.parents:
        return "es tu carpeta personal o una que la contiene"
    if (resuelta / ".git").exists():
        return "es un repositorio git"
    return None


def _nombre(ruta: Path) -> str:
    return ruta.name + ("/" if ruta.is_dir() and not ruta.is_symlink() else "")


def _borrar(ruta: Path) -> None:
    if ruta.is_symlink() or ruta.is_junction():
        # Se quita el enlace, no lo que apunta. Un junction de Windows no es
        # symlink para Python y `shutil.rmtree` se niega a borrarlo.
        try:
            ruta.unlink()
        except OSError:
            ruta.rmdir()
    elif ruta.is_dir():
        shutil.rmtree(ruta)
    else:
        ruta.unlink()


def limpiar_estado(
    directorio: Path,
    *,
    purge: bool,
    dry_run: bool,
    confirmar: ConfirmarBorrado | None,
) -> InstallResult:
    """Borra lo regenerable del estado de mag, o todo con `purge`."""
    previo = "[dry-run] " if dry_run else ""
    if not directorio.exists():
        return InstallResult(
            success=True,
            message=f"{previo}No hay estado en {directorio}: nada que borrar.",
        )
    motivo = directorio_intocable(directorio)
    if motivo is not None:
        return InstallResult(
            success=False,
            message=f"No se borra {directorio}: {motivo}.",
            hint="Revisa MULTIAGENTG_HOME: debe apuntar a la carpeta de estado de mag.",
        )
    if not directorio.is_dir():
        return InstallResult(
            success=False, message=f"{directorio} no es un directorio."
        )
    lock = directorio / "mag.lock"
    if lock.exists() and doctor.check_lock(directorio).status is doctor.Status.WARN:
        return InstallResult(
            success=False,
            message="Hay una instancia de MultiAgentG activa: no se borra su estado.",
            hint="Ciérrala y vuelve a intentarlo.",
        )

    if purge:
        entradas = tuple(sorted(directorio.iterdir()))
    else:
        entradas = tuple(
            directorio / nombre
            for nombre in REGENERABLE
            if (directorio / nombre).exists() or (directorio / nombre).is_symlink()
        )
    if not entradas:
        return InstallResult(
            success=True,
            message=f"{previo}Nada que borrar en {directorio}.",
        )
    listado = "\n".join(f"  {_nombre(ruta)}" for ruta in entradas)
    cambio = "Borraría" if dry_run else "Se borra"
    if dry_run:
        return InstallResult(
            success=True,
            message=f"[dry-run] {cambio} de {directorio}:\n{listado}",
            hint="Ejecuta sin --dry-run para borrar."
            + ("" if purge else " Con --purge se borra todo el estado."),
        )
    plan = PlanBorrado(directorio, entradas, purge)
    if confirmar is None or not confirmar(plan):
        return InstallResult(
            success=False,
            message="Borrado no confirmado: no se ha tocado nada.",
            hint="Repite y confirma, o usa --yes.",
        )

    fallos: list[str] = []
    for ruta in entradas:
        try:
            _borrar(ruta)
        except OSError as exc:
            fallos.append(f"{ruta.name}: {exc.strerror or exc}")
    if purge and not fallos:
        with contextlib.suppress(OSError):
            directorio.rmdir()
    if fallos:
        return InstallResult(
            success=False,
            message=f"No se pudo borrar todo de {directorio}.",
            hint="; ".join(fallos),
        )
    return InstallResult(
        success=True,
        message=f"Borradas {len(entradas)} entradas de {directorio}.",
        hint=(
            "El programa en sí se quita con el gestor con el que se instaló "
            "(pipx, uv tool o pip)."
            if purge
            else "Se conservan sesiones, ajustes y secretos; `--purge` los borra."
        ),
    )
