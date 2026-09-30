"""Esquinas, severidad y gatillos del loop post-PR (dominio puro)."""

from dataclasses import dataclass, field
from fnmatch import fnmatch


class Severidad:
    BLOQUEANTE = "bloqueante"
    AVISO = "aviso"


ESQUINAS: tuple[tuple[str, str], ...] = (
    ("1-alcance", "Alcance PR + superficie ejecutable"),
    ("2-foto-base", "Stack y foto base"),
    ("3-salud-codigo", "Salud de codigo: muerto, duplicados, capas"),
    ("4-tests-gates", "Tests esquina + gates"),
    ("5-config-deps", "Config, env y dependencias"),
    ("6-seguridad", "Seguridad: secretos, CVE, permisos"),
    ("7-contratos-migraciones", "Contratos y migraciones"),
    ("8-docs-trazabilidad", "Docs + trazabilidad"),
    ("9-tareas-gobernanza", "Tareas + gobernanza"),
    ("10-runtime-informe", "Runtime + informe"),
)

_IDS = tuple(ident for ident, _titulo in ESQUINAS)

_LIGERO = ("1-alcance", "2-foto-base", "9-tareas-gobernanza")

_MANIFESTS = ("uv.lock", "pyproject.toml", "package.json", "package-lock.json")


def _es_docs_o_tests(ficheros: list[str]) -> bool:
    return bool(ficheros) and all(
        f.startswith("docs/") or f.startswith("tests/") for f in ficheros
    )


def esquinas_activas(
    ficheros: list[str], full: bool = False, solo: tuple[str, ...] = ()
) -> list[str]:
    """Qué esquinas inspecciona la ronda (puro: solo mira la lista)."""
    if solo:
        return [ident for ident in _IDS if ident in solo]
    if full:
        return list(_IDS)
    activas = ["1-alcance", "2-foto-base", "9-tareas-gobernanza"]
    for f in ficheros:
        if f in _MANIFESTS:
            for ident in ("5-config-deps", "8-docs-trazabilidad"):
                if ident not in activas:
                    activas.append(ident)
        if (
            f.startswith("migrations/")
            or f.startswith("proto/")
            or f in ("schema.sql", "openapi.yaml", "openapi.json")
        ) and "7-contratos-migraciones" not in activas:
            activas.append("7-contratos-migraciones")
        if (
            f.startswith("src/")
            and ("server" in f or "/api/" in f or "handler" in f or "worker" in f)
            and "10-runtime-informe" not in activas
        ):
            activas.append("10-runtime-informe")
    if _es_docs_o_tests(ficheros) and len(ficheros) < 5:
        return [ident for ident in activas if ident in _LIGERO]
    orden = {ident: i for i, ident in enumerate(_IDS)}
    return sorted(activas, key=lambda ident: orden[ident])


@dataclass(frozen=True)
class Hallazgo:
    esquina: str
    severidad: str
    detalle: str
    evidencia: str = ""


@dataclass(frozen=True)
class InformeRonda:
    pr: str
    rama: str
    ficheros: tuple[str, ...] = ()
    foto_base: dict[str, str] = field(default_factory=dict)
    por_fase: dict[str, str] = field(default_factory=dict)
    no_resueltos: tuple[Hallazgo, ...] = ()
    siguiente_prompt: str = ""


def coincide_glob(ruta: str, patron: str) -> bool:
    """Un glob contra una ruta (se usa en tests de patrones, no en gatillos)."""
    return fnmatch(ruta, patron)
