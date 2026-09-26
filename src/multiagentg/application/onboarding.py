"""Primera arranque: pendiente una vez, proyecto por defecto opcional."""

from pathlib import Path

MARCA = ".primer-arranque-ok"
PROYECTO_DEFECTO = "Mi proyecto"


def _marca(state_dir) -> Path:
    return Path(state_dir) / MARCA


def arranque_pendiente(state_dir) -> bool:
    """True solo antes del primer arranque completado."""
    return not _marca(state_dir).is_file()


def completar_arranque(state_dir, crear_proyecto: bool = True):
    """Marca el arranque; crea el proyecto solo la primera vez."""
    if not arranque_pendiente(state_dir):
        return None
    proyecto = None
    if crear_proyecto:
        proyecto = _junto_a_estado(state_dir) / PROYECTO_DEFECTO
        proyecto.mkdir(parents=True, exist_ok=True)
    _marca(state_dir).write_text("ok\n", encoding="utf-8")
    return proyecto


def _junto_a_estado(state_dir) -> Path:
    base = Path(state_dir)
    docs = base.parent / "Documents"
    return docs if docs.is_dir() else base.parent
