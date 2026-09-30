"""El árbol vendido commiteado es el que declara su manifiesto.

`vendor/openhands/MANIFEST.sha256` lista cada fichero del servidor vendido con
su sha256. Si un patrón de `.gitignore` se come una parte del árbol (pasó con
`workspace/`, que dejó fuera `sdk/workspace/` y `workspace/`), el clon limpio
no puede importar el servidor aunque el puesto que lo commiteó sí. Los hashes
se tomaron en Windows: se acepta el contenido con LF o con CRLF.
"""

import hashlib
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
VENDOR = RAIZ / "vendor" / "openhands"

# Parches propios sobre el vendor, cada uno con su test (HANDOFF §4, trampa 11).
PARCHEADOS = {
    "sdk/utils/command.py",
    "sdk/llm/utils/telemetry.py",
    "sdk/git/cached_repo.py",
    "agent_server/skills_service.py",
    "agent_server/tool_router.py",
    "agent_server/conversation_router.py",
    "agent_server/sub_agents_router.py",
}


def _entradas() -> dict[str, str]:
    entradas = {}
    for linea in (VENDOR / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        if not linea.strip() or linea.startswith("#"):
            continue
        digest, ruta = linea.split("  ", 1)
        if "__pycache__" not in ruta:
            entradas[ruta] = digest
    return entradas


def _rastreados() -> set[str]:
    salida = subprocess.run(
        ["git", "ls-files", "-z", "vendor/openhands"],
        cwd=RAIZ,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    prefijo = "vendor/openhands/"
    return {r[len(prefijo) :] for r in salida.split("\0") if r}


def test_cada_fichero_del_manifiesto_esta_en_git():
    faltan = sorted(set(_entradas()) - _rastreados())
    assert faltan == []


def test_cada_fichero_coincide_con_su_hash():
    distintos = []
    for ruta, digest in _entradas().items():
        if ruta in PARCHEADOS:
            continue
        datos = (VENDOR / ruta).read_bytes()
        lf = datos.replace(b"\r\n", b"\n")
        variantes = {
            hashlib.sha256(v).hexdigest() for v in (lf, lf.replace(b"\n", b"\r\n"))
        }
        if digest not in variantes:
            distintos.append(ruta)
    assert distintos == []
