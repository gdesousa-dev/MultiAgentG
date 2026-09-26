"""Bitácora por arranque: fichero por ámbito, rotación, limpieza y export."""

import json
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path


def iniciar(base, max_bytes: int = 5 * 1024 * 1024, max_dias: int = 7) -> Path:
    """Crea el dir del arranque y limpia los viejos. Devuelve el dir."""
    raiz = Path(base) / "logs"
    sello = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    run = raiz / sello
    run.mkdir(parents=True, exist_ok=True)
    _limpiar(raiz, max_dias)
    _guardar_limites(run, max_bytes)
    return run


def escribir(run, ambito: str, mensaje: str, extra: dict | None = None) -> None:
    """Añade una línea JSON; rota si pasa el tope."""
    run = Path(run)
    nombre = "".join(c if c.isalnum() or c in "_-." else "_" for c in ambito) or "main"
    ruta = run / (nombre + ".log")
    linea = json.dumps(
        {"ts": _ahora(), "ambito": nombre, "mensaje": mensaje, "extra": extra or {}},
        ensure_ascii=False,
    )
    with open(ruta, "a", encoding="utf-8") as fh:
        fh.write(linea + "\n")
    if ruta.stat().st_size > _limite(run):
        _rotar(ruta)


def cola(run, lineas: int = 1000) -> str:
    """Últimas líneas de todos los ficheros del arranque."""
    textos = []
    for ruta in sorted(Path(run).glob("*.log")):
        if ruta.suffixes[-2:] == [".log", ".1"]:
            continue
        try:
            textos.extend(ruta.read_text(encoding="utf-8").splitlines())
        except OSError:
            continue
    return "\n".join(textos[-max(1, lineas) :])


def exportar(base, destino) -> Path:
    """Zip con manifiesto + logs para diagnóstico."""
    base = Path(base)
    destino = Path(destino)
    manifiesto = {
        "generado": _ahora(),
        "arranques": sorted(p.name for p in (base / "logs").glob("*") if p.is_dir()),
    }
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zip:
        zip.writestr("manifest.json", json.dumps(manifiesto, indent=2))
        for ruta in sorted((base / "logs").rglob("*.log")):
            zip.write(ruta, ruta.relative_to(base).as_posix())
    return destino


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _guardar_limites(run: Path, max_bytes: int) -> None:
    (run / ".max_bytes").write_text(str(max_bytes), encoding="utf-8")


def _limite(run: Path) -> int:
    try:
        return int((Path(run) / ".max_bytes").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return 5 * 1024 * 1024


def _rotar(ruta: Path) -> None:
    try:
        if ruta.with_suffix(".log.1").exists():
            ruta.with_suffix(".log.1").unlink()
        ruta.rename(ruta.with_suffix(".log.1"))
    except OSError:
        pass


def _limpiar(raiz: Path, max_dias: int) -> None:
    corte = time.time() - max_dias * 24 * 60 * 60
    try:
        entradas = list(raiz.iterdir())
    except OSError:
        return
    for entrada in entradas:
        try:
            if entrada.is_dir() and entrada.stat().st_mtime < corte:
                shutil.rmtree(entrada, ignore_errors=True)
        except OSError:
            continue
