"""El plan de producto no promete verificación que el repo no tiene (P-064).

`PLAN-ORQUESTACION.md` decía «`SHA256SUMS` + firma cosign» y no existía ni una cosa
ni la otra. Lo que sí hay: `scripts/build-setup.ps1` escribe el sha256 del setup.
Una verificación nombrada en el plan tiene que estar producida por algún script o
workflow; si no, el plan la cuenta como pendiente sin usar su nombre de promesa.
"""

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
PLAN = RAIZ / "docs" / "specs" / "001-orchestration" / "spec.md"
PRODUCEN = ("scripts", ".github", "installer")
PROMESAS = ("SHA256SUMS", "cosign")


def _texto_de_lo_que_produce() -> str:
    partes = [
        ruta.read_text("utf-8", errors="replace")
        for carpeta in PRODUCEN
        for ruta in (RAIZ / carpeta).rglob("*")
        if ruta.is_file() and ruta.suffix in {".ps1", ".py", ".yml", ".iss", ".sh"}
    ]
    return "\n".join(partes).lower()


def test_cada_verificacion_que_nombra_el_plan_la_produce_el_repo():
    plan = PLAN.read_text("utf-8")
    producido = _texto_de_lo_que_produce()
    sin_producir = [
        promesa
        for promesa in PROMESAS
        if promesa.lower() in plan.lower() and promesa.lower() not in producido
    ]
    assert not sin_producir, (
        f"el plan nombra {sin_producir} y ningún script ni workflow lo produce"
    )


def test_el_plan_dice_el_sha256_que_si_escribe_el_script_del_setup():
    plan = PLAN.read_text("utf-8")
    script = (RAIZ / "scripts" / "build-setup.ps1").read_text("utf-8")
    assert "Get-FileHash" in script and "SHA256" in script
    assert "build-setup.ps1" in plan and "sha256" in plan.lower()
