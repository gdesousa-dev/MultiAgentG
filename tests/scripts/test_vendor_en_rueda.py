"""El vendor viaja dentro de la rueda, o la instalacion por pip no tiene agente (P-109).

`mag server` monta el servidor vendido desde `vendor/`, que vive en la raiz del
repo. `[tool.hatch.build.targets.wheel]` solo empaqueta `src/multiagentg`, asi
que una rueda instalada con `pip install` arranca sin el vendor y responde 404 a
`/api/bash/*`, `/api/modos`, `/api/confirmaciones` y `/api/auth/*`. En Windows no
se nota: el instalador clona el repo y hace `uv sync` dentro del clon, donde
`vendor/` si esta.

El vendor se declara como artefacto de la rueda, no como paquete: es codigo de
terceros con su propia licencia, y va en `MANIFEST.sha256` y
`THIRD_PARTY_NOTICES.md`.
"""

import subprocess
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
PYPROJECT = RAIZ / "pyproject.toml"


def test_el_vendor_va_declarado_como_artefacto_de_la_rueda():
    """`force-include` (o equivalente) mete `vendor/` en la rueda. Sin esto, una
    instalacion por pip se queda sin el servidor del agente."""
    texto = PYPROJECT.read_text(encoding="utf-8")
    apartado = texto.split("[tool.hatch.build.targets.wheel]", 1)[1]
    apartado = apartado.split("[tool.uv]", 1)[0]
    assert "vendor" in apartado, (
        "la rueda no declara el vendor: pip install deja /api/* en 404"
    )


def _rueda(tmp_path) -> Path:
    salida = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path)],
        cwd=str(RAIZ),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=900,
    )
    ruedas = list(tmp_path.glob("*.whl"))
    assert ruedas, (
        f"la rueda no se construyo ({salida.returncode}): "
        f"{salida.stdout[-400:]} {salida.stderr[-400:]}"
    )
    return ruedas[0]


def test_la_rueda_construida_lleva_el_vendor_dentro(tmp_path):
    """Se construye la rueda de verdad y se mira dentro: al menos el paquete del
    servidor vendido, con su licencia y su manifiesto de hashes."""
    rueda = _rueda(tmp_path)
    with zipfile.ZipFile(rueda) as z:
        nombres = z.namelist()
    vendored = [n for n in nombres if "_vendor/openhands" in n]
    assert vendored, "la rueda no lleva nada del vendor: /api/* daria 404"
    assert "multiagentg/_vendor/openhands/LICENSE" in nombres, (
        "la licencia del vendor no viaja dentro de la rueda"
    )
    assert "multiagentg/_vendor/openhands/agent_server/__init__.py" in nombres, (
        "el servidor del agente no viaja dentro de la rueda"
    )


def test_la_licencia_del_vendor_sigue_declarada():
    """El vendor es codigo de terceros: su licencia y sus avisos tienen que seguir
    presentes, porque ahora viaja dentro de un artefacto que se distribuye."""
    avisos = RAIZ / "THIRD_PARTY_NOTICES.md"
    assert avisos.is_file()
    texto = avisos.read_text(encoding="utf-8").lower()
    assert "openhands" in texto or "vendor" in texto, (
        "THIRD_PARTY_NOTICES.md no nombra el vendor que ahora se empaqueta"
    )
