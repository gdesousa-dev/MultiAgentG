"""Bitácora por arranque: fichero por ámbito, rotación, limpieza y export sin credenciales."""

import io
import json
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from multiagentg.infrastructure.diagnostics import publish


def iniciar(base, max_bytes: int = 5 * 1024 * 1024, max_dias: int = 7) -> Path:
    """Crea el dir del arranque y limpia los viejos. Devuelve el dir.

    Retención, con los valores por defecto: cada fichero de ámbito rota al
    pasar de `max_bytes` (5 MiB, ver `_rotar` y `_limite`), y un arranque de
    más de `max_dias` días (7, ver `_limpiar`) se borra al crear el
    siguiente. `limites` devuelve esta pareja tal como la declara esta
    firma, para que quien la enseña (`mag logs`) no repita los números.
    """
    raiz = Path(base) / "logs"
    sello = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    run = raiz / sello
    run.mkdir(parents=True, exist_ok=True)
    _limpiar(raiz, max_dias)
    _guardar_limites(run, max_bytes)
    return run


def del_servicio(base) -> Path:
    """The log of the per-user service: one file, next to the runs (spec 028).

    Named here because two packages that do not import each other open it: the
    service that launches the worker and the relay that replaces it.
    """
    return Path(base) / "logs" / "service.log"


def limites() -> tuple[int, int]:
    """Retention as `iniciar` declares it: bytes per scope file, days per run.

    Read from the defaults where they are defined, so a caller that shows
    them (the CLI) repeats no number that can drift from this file.
    """
    import inspect

    firma = inspect.signature(iniciar).parameters
    return (int(firma["max_bytes"].default), int(firma["max_dias"].default))


def escribir(run, ambito: str, mensaje: str, extra: dict | None = None) -> None:
    """Añade una línea JSON; rota si pasa el tope."""
    run = Path(run)
    nombre = nombre_de_ambito(ambito)
    ruta = run / (nombre + ".log")
    linea = json.dumps(
        {"ts": _ahora(), "ambito": nombre, "mensaje": mensaje, "extra": extra or {}},
        ensure_ascii=False,
    )
    with open(ruta, "a", encoding="utf-8") as fh:
        fh.write(linea + "\n")
    if ruta.stat().st_size > _limite(run):
        _rotar(ruta)


def nombre_de_ambito(ambito: str) -> str:
    """The scope as it names its log file: the rule `escribir` sanitizes with,
    so a query for a scope with odd characters finds the file it wrote."""
    return "".join(c if c.isalnum() or c in "_-." else "_" for c in ambito) or "main"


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


def registros(run, ambito: str | None = None) -> list[dict]:
    """Parsed records of a run, oldest first; of one scope when `ambito` is given.

    The structured twin of `cola`: same files, same skip of the rotated
    generation (`.log.1`), but parsed and ordered by time so a caller can
    filter, count and tail them. A scope filter selects the file
    `escribir` would have written for that scope name. A line that is not
    JSON is skipped instead of failing the read: one broken line must not
    hide the records around it.
    """
    run = Path(run)
    nombre = nombre_de_ambito(ambito) if ambito else None
    registros = []
    for ruta in sorted(run.glob("*.log")):
        if nombre is not None and ruta.stem != nombre:
            continue
        try:
            lineas = ruta.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for linea in lineas:
            try:
                registros.append(json.loads(linea))
            except json.JSONDecodeError:
                continue
    registros.sort(key=lambda registro: str(registro.get("ts", "")))
    return registros


def arranques(base) -> list[str]:
    """Run directory names under `<base>/logs`, oldest first (the stamp sorts)."""
    raiz = Path(base) / "logs"
    return sorted(p.name for p in raiz.glob("*") if p.is_dir())


#: What replaces a payload that carried a credential. The kinds found travel
#: in `extra.redaccion`; the value never does.
_MARCA = "[redacted]"


def enmascarar(linea: str) -> str:
    """A log line with every credential masked, keeping its time and scope.

    `domain.secretos.hallazgos` answers which credential SHAPES the line
    carries —never their values—, so the line is rebuilt from its own JSON
    keeping `ts` and `ambito` (when it happened, which scope wrote it) and
    replacing the payload with the kinds found. Only `ts` and `ambito`
    survive: any other key goes, so a credential written into an unexpected
    field cannot outlive the mask. A line that is not JSON is replaced whole:
    a truncated line that carries a credential is the one most likely to be
    pasted into a report.
    """
    from multiagentg.domain import secretos

    tipos = secretos.hallazgos(linea)
    if not tipos:
        return linea
    try:
        original = json.loads(linea)
    except json.JSONDecodeError:
        original = {}
    if not isinstance(original, dict):
        original = {}
    limpio = {
        "ts": original.get("ts"),
        "ambito": original.get("ambito"),
        "mensaje": _MARCA,
        "extra": {"redaccion": list(tipos)},
    }
    return json.dumps(limpio, ensure_ascii=False)


def paquete(base, runs: list[str] | None = None) -> bytes:
    """El zip de `exportar`, en memoria: quien lo publica decide dónde.

    Es el artefacto que viaja a un informe, así que ninguna línea se escribe
    tal cual: `enmascarar` la reconstruye sin credenciales y el manifiesto
    cuenta cuántas se enmascararon.
    """
    base = Path(base)
    raiz = base / "logs"
    enmascaradas = 0
    contenido = []
    for ruta in sorted(raiz.rglob("*.log")):
        if runs is not None and ruta.relative_to(raiz).parts[0] not in runs:
            continue
        lineas = []
        for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
            limpia = enmascarar(linea)
            enmascaradas += limpia != linea
            lineas.append(limpia)
        contenido.append(
            (
                ruta.relative_to(base).as_posix(),
                "".join(linea + "\n" for linea in lineas),
            )
        )
    manifiesto = {
        "generado": _ahora(),
        "arranques": sorted(runs) if runs is not None else arranques(base),
        "lineas_enmascaradas": enmascaradas,
    }
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as zip:
        zip.writestr("manifest.json", json.dumps(manifiesto, indent=2))
        for nombre, texto in contenido:
            zip.writestr(nombre, texto)
    return salida.getvalue()


def exportar(base, destino, runs: list[str] | None = None) -> Path:
    """Zip con manifiesto + logs para diagnóstico en `destino`, que no existe.

    El zip aparece entero y nunca sustituye a un fichero (`publish.Collision`).
    Con `runs` se limita a esos arranques (por defecto, todos); es lo que usa
    `mag logs export --run`.
    """
    destino = Path(destino)
    return publish.publish(
        destino.parent, destino.name, paquete(base, runs), private=False
    )


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _guardar_limites(run: Path, max_bytes: int) -> None:
    (run / ".max_bytes").write_text(str(max_bytes), encoding="utf-8")


def _limite(run: Path) -> int:
    """Rotation limit of the run's files: the `.max_bytes` `iniciar` wrote (5
    MiB by default), or the same 5 MiB when the marker cannot be read."""
    try:
        return int((Path(run) / ".max_bytes").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return 5 * 1024 * 1024


def _rotar(ruta: Path) -> None:
    """Rotation of a scope file: the oversized `.log` becomes `.log.1`, the
    previous generation goes, and the scope writes a fresh file. `cola` and
    `registros` skip the rotated generation: it is history, not the tail."""
    try:
        if ruta.with_suffix(".log.1").exists():
            ruta.with_suffix(".log.1").unlink()
        ruta.rename(ruta.with_suffix(".log.1"))
    except OSError:
        pass


def _limpiar(raiz: Path, max_dias: int) -> None:
    """Retention of the runs: a run directory older than `max_dias` days (7 by
    default, `iniciar`) is deleted when the next run starts. The cut follows
    the directory's mtime, which a restart refreshes."""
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
