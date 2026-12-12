"""Auditoría de dependencias: la séptima puerta de la CI (job `dependencias`).

El dueño no quiere correos de un robot que actualiza versiones: quiere que la
CI avise si una dependencia tiene una vulnerabilidad conocida, y que se
arregle (decisión del 2026-10-01). Este script:

- exporta el lock de Python (`uv export --frozen`) y lo pasa por `pip-audit`,
  con la versión fijada en `PIP_AUDIT`;
- pasa el lock del canvas por `npm audit --omit=dev` (lo que llega al
  producto; las herramientas de desarrollo no se sirven);
- descuenta los avisos aceptados en `auditoria_excepciones.toml`, cada uno con
  su motivo escrito;
- y sale con 1 si queda alguno, con una anotación `::error::` por aviso para
  que se lea en el check-run.

Las dos consultas salen a los mismos registros de donde ya se descargan los
paquetes (PyPI y el registro de npm); no hay más tráfico.
"""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CANVAS = RAIZ / "vendor" / "agent-canvas"
EXCEPCIONES = Path(__file__).with_name("auditoria_excepciones.toml")
PIP_AUDIT = "pip-audit==2.10.1"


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
    npm = "npm.cmd" if os.name == "nt" else "npm"
    resultado = subprocess.run(
        [npm, "audit", "--omit=dev", "--json"],
        cwd=CANVAS,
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


def main() -> int:
    aceptados = cargar_excepciones()
    with tempfile.TemporaryDirectory(prefix="auditoria-") as carpeta:
        avisos = auditar_python(Path(carpeta)) + auditar_npm()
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
