"""Dependency audit: the seventh gate of the CI (job `dependencias`).

The owner wants no robot that updates versions: the CI says when a dependency has
a known vulnerability, and that gets fixed (decision of 2026-10-01). This script:

- exports the Python lock (`uv export --frozen`) and gives it to `pip-audit`, at
  the version pinned in `PIP_AUDIT`;
- gives the canvas and desktop locks to `npm audit --omit=dev` (what reaches
  the product; development tools are not served);
- asks OSV, which carries the RustSec advisories, about each registry crate of
  the desktop app's `Cargo.lock`, without Rust and without compiling;
- drops the advisories accepted in `auditoria_excepciones.toml`, each with its
  reason in writing;
- and exits with 1 if any is left, with one `::error::` annotation each so that
  it can be read in the check run.

PyPI and the npm registry are where the packages already come from. OSV is sent
the names and versions of the crates, nothing else.
"""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CANVAS = RAIZ / "vendor" / "agent-canvas"
DESKTOP = RAIZ / "desktop-tauri"
EXCEPCIONES = Path(__file__).with_name("auditoria_excepciones.toml")
PIP_AUDIT = "pip-audit==2.10.1"
CARGO_LOCK = RAIZ / "desktop-tauri" / "Cargo.lock"
OSV = "https://api.osv.dev/v1"
# The most queries that one `querybatch` request takes.
OSV_BATCH = 1000


@dataclass(frozen=True)
class Aviso:
    ecosistema: str
    paquete: str
    version: str
    ids: tuple[str, ...]
    resumen: str
    rango: str = ""

    def texto(self) -> str:
        partes = [self.ecosistema, self.paquete]
        if self.version:
            partes.append(self.version)
        if self.rango:
            partes.append(f"rango vulnerable {self.rango}")
        return f"{' '.join(partes)}: {', '.join(self.ids)} {self.resumen}".strip()


def avisos_python(informe: dict) -> list[Aviso]:
    """Los avisos del JSON de `pip-audit -f json` (id principal y alias)."""
    avisos = []
    for dependencia in informe.get("dependencies", []):
        vistos = set()
        for vuln in dependencia.get("vulns", []):
            ids = (vuln["id"], *vuln.get("aliases", []))
            if vuln["id"] in vistos:
                continue
            vistos.add(vuln["id"])
            avisos.append(
                Aviso(
                    "python",
                    dependencia["name"],
                    dependencia.get("version", ""),
                    ids,
                    vuln.get("description", "")[:160],
                )
            )
    return avisos


def avisos_npm(informe: dict) -> list[Aviso]:
    """Los avisos del JSON de `npm audit --json` (v2), uno por advisory.

    Un paquete que solo es vulnerable porque depende de otro (`via` con un
    nombre) no añade aviso propio: el aviso es el del paquete de origen.
    """
    avisos = []
    vistos = set()
    for paquete in informe.get("vulnerabilities", {}).values():
        for via in paquete.get("via", []):
            if not isinstance(via, dict):
                continue
            ghsa = via.get("url", "").rsplit("/", 1)[-1]
            clave = (via.get("name", ""), ghsa)
            if clave in vistos:
                continue
            vistos.add(clave)
            avisos.append(
                Aviso(
                    "npm",
                    via.get("name", paquete.get("name", "")),
                    "",
                    (ghsa,),
                    f"[{via.get('severity', '?')}] {via.get('title', '')}",
                    rango=via.get("range", ""),
                )
            )
    return avisos


def cargar_excepciones(ruta: Path = EXCEPCIONES) -> set[str]:
    """Los ids aceptados. Una excepción sin motivo no vale."""
    if not ruta.exists():
        return set()
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    aceptados = set()
    for entrada in datos.get("excepcion", []):
        if not str(entrada.get("motivo", "")).strip():
            raise ValueError(f"excepción sin motivo: {entrada.get('id')}")
        aceptados.add(str(entrada["id"]))
    return aceptados


def pendientes(avisos: list[Aviso], aceptados: set[str]) -> list[Aviso]:
    """Los avisos que ninguna excepción cubre (por id o por cualquier alias)."""
    return [a for a in avisos if not aceptados.intersection(a.ids)]


def _requisitos_python(destino: Path) -> None:
    salida = subprocess.run(
        [
            "uv",
            "export",
            "--frozen",
            "--no-emit-project",
            "--no-hashes",
            "--all-extras",
        ],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    lineas = [
        linea
        for linea in salida.splitlines()
        if linea.strip() and not linea.lstrip().startswith(("#", "-"))
    ]
    destino.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def auditar_python(carpeta: Path) -> list[Aviso]:
    requisitos = carpeta / "requisitos.txt"
    informe = carpeta / "pip-audit.json"
    _requisitos_python(requisitos)
    resultado = subprocess.run(
        [
            "uvx",
            "--from",
            PIP_AUDIT,
            "pip-audit",
            "-r",
            str(requisitos),
            "--disable-pip",
            "--no-deps",
            "--progress-spinner",
            "off",
            "-f",
            "json",
            "-o",
            str(informe),
        ],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )
    # 0: sin avisos; 1: con avisos. Cualquier otra cosa es que no auditó.
    if resultado.returncode not in (0, 1) or not informe.exists():
        raise RuntimeError("pip-audit no pudo auditar:\n" + resultado.stderr[-2000:])
    return avisos_python(json.loads(informe.read_text(encoding="utf-8")))


def auditar_npm() -> list[Aviso]:
    """The advisories of the two npm locks: the canvas and the desktop page."""
    return [aviso for folder in (CANVAS, DESKTOP) for aviso in _audit_lock(folder)]


def _audit_lock(folder: Path) -> list[Aviso]:
    npm = "npm.cmd" if os.name == "nt" else "npm"
    resultado = subprocess.run(
        [npm, "audit", "--omit=dev", "--json"],
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    try:
        informe = json.loads(resultado.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "npm audit no devolvió JSON:\n" + resultado.stderr[-2000:]
        ) from exc
    if "vulnerabilities" not in informe:
        raise RuntimeError("npm audit no pudo auditar:\n" + resultado.stdout[-2000:])
    return avisos_npm(informe)


def cargo_packages(lock: Path) -> list[tuple[str, str]]:
    """The crates of the lock that come from a registry, as `(name, version)`."""
    data = tomllib.loads(lock.read_text(encoding="utf-8"))
    found = sorted(
        {
            (package["name"], package["version"])
            for package in data.get("package", [])
            if package.get("source", "").startswith("registry+")
        }
    )
    if not found:
        raise RuntimeError(f"{lock.name} names no registry crate: nothing was audited")
    return found


def osv(path: str, body: dict | None = None) -> dict:
    """One call to the OSV API: a POST when there is a body."""
    request = urllib.request.Request(
        f"{OSV}/{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"OSV could not audit ({path}): {exc}") from exc


def cargo_advisories(
    packages: list[tuple[str, str]], ask: Callable[..., dict]
) -> list[Aviso]:
    """The advisories OSV holds for those crates; a withdrawn one does not count."""
    # `(name, version, page token)`; the first page has no token.
    pending = [(name, version, "") for name, version in packages]
    hits = set()
    while pending:
        batch, pending = pending[:OSV_BATCH], pending[OSV_BATCH:]
        queries = []
        for name, version, token in batch:
            query = {
                "package": {"name": name, "ecosystem": "crates.io"},
                "version": version,
            }
            queries.append(query | {"page_token": token} if token else query)
        results = ask("querybatch", {"queries": queries})["results"]
        for (name, version, _), result in zip(batch, results, strict=True):
            hits.update((name, version, v["id"]) for v in result.get("vulns", []))
            if token := result.get("next_page_token"):
                pending.append((name, version, token))

    advisories = []
    for name, version, advisory in sorted(hits):
        # The batch answers with ids only; the aliases, which the exceptions may
        # name, and the withdrawal are in the record.
        record = ask(f"vulns/{advisory}")
        if "withdrawn" in record:
            continue
        ids = (advisory, *record.get("aliases", []))
        summary = record.get("summary", "")[:160]
        advisories.append(Aviso("rust", name, version, ids, summary))
    return advisories


def main() -> int:
    aceptados = cargar_excepciones()
    with tempfile.TemporaryDirectory(prefix="auditoria-") as carpeta:
        avisos = auditar_python(Path(carpeta)) + auditar_npm()
    avisos += cargo_advisories(cargo_packages(CARGO_LOCK), osv)
    quedan = pendientes(avisos, aceptados)
    for aviso in quedan:
        print(f"::error::{aviso.texto()}")
    aceptadas = len(avisos) - len(quedan)
    print(
        f"auditoría: {len(avisos)} avisos, {aceptadas} aceptados con motivo, "
        f"{len(quedan)} pendientes"
    )
    return 1 if quedan else 0


if __name__ == "__main__":
    sys.exit(main())
