"""Prepara installer/stage/deps con los instaladores pineados del manifiesto.

Lee installer/third_party.toml, descarga la primera URL de cada herramienta
y verifica el sha256 ANTES de darla por buena. Lo ya descargado y verificado
se respeta. El setup monolito (installer/mag.iss) empaqueta esa carpeta y el
instalador la consume sin red via MAG_OFFLINE_DEPS.

Uso: python scripts/stage_offline_deps.py [--dest installer/stage/deps]
"""

import hashlib
import sys
import tomllib
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "installer" / "third_party.toml"
DEFAULT_DEST = REPO / "installer" / "stage" / "deps"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _basename(url: str) -> str:
    return url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]


def stage(dest: Path) -> int:
    manifest = tomllib.loads(MANIFEST.read_text(encoding="utf-8"))
    tools = manifest["tool"]
    dest.mkdir(parents=True, exist_ok=True)
    missing: list[str] = []
    for name, spec in tools.items():
        url = spec["urls"][0]
        expected = spec["sha256"].lower()
        target = dest / _basename(url)
        if target.is_file() and _sha256(target) == expected:
            print(f"= {name}: ya verificado {target.name}")
            continue
        print(f"+ {name}: descarga {url}")
        request = urllib.request.Request(
            url, headers={"User-Agent": "MultiAgentG-stage/1.0"}
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            print(f"! {name}: sha256 distinto al manifiesto, se descarta")
            missing.append(name)
            continue
        target.write_bytes(data)
        print(f"ok {name}: verificado {target.name} ({len(data)} B)")
    if missing:
        print(f"ERROR: sin pieza verificada: {', '.join(missing)}")
        return 1
    print(f"Listo: {len(tools)} piezas en {dest}")
    return 0


def main(argv: list[str]) -> int:
    dest = Path(argv[1]) if len(argv) > 1 else DEFAULT_DEST
    return stage(dest)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
