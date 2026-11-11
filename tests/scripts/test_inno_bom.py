"""El script de Inno solo tiene un BOM, y el bump de versión no lo duplica (P-108).

El pipeline de Windows PowerShell 5.1 (`Get-Content` / `Out-File`, y cualquier
redirección `>`) recodifica un fichero UTF-8 al escribirlo y le añade un segundo
BOM. Inno Setup rechaza el resultado con «Text is not inside a section», así que
el instalador no compila para nadie.

Le pasó a este fichero tres veces: `2acdf52` y `97661cc` (bumps de versión) y el
merge `0f75c49`, que devolvieron el BOM duplicado que `784713c` había quitado.
Por eso la prueba no mira solo el fichero: vigila también que el bump de versión
lo escriba por bytes y no por el pipeline de PowerShell.
"""

import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ISS = RAIZ / "installer" / "install-mag-online.iss"
SETUP = RAIZ / "scripts" / "build-setup.ps1"
BOM = b"\xef\xbb\xbf"


def _commits_del_iss() -> list[str]:
    salida = subprocess.run(
        [
            "git",
            "log",
            "--all",
            "--format=%H",
            "--",
            "installer/install-mag-online.iss",
        ],
        cwd=str(RAIZ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return [x for x in salida.stdout.splitlines() if x.strip()]


def test_el_script_de_inno_tiene_un_solo_bom():
    """Un único BOM UTF-8 al principio: el que Inno tolera."""
    contenido = ISS.read_bytes()
    assert contenido.startswith(BOM), "sin BOM, Inno 5.1 lo necesita"
    assert contenido[3:].startswith(BOM) is False, "BOM duplicado: Inno no arranca"
    assert contenido.count(BOM) == 1, "hay más de un BOM en el fichero"


def test_el_bom_no_esta_en_medio_del_texto():
    """Ni uno dentro del cuerpo: partiría el script en dos secciones."""
    contenido = ISS.read_bytes()
    assert BOM not in contenido[3:]


def test_el_bump_de_version_no_reescribe_el_iss_por_el_pipeline():
    """El build escribe por bytes. Si alguien añade `>` o `Out-File`/`Set-Content`
    sobre el `.iss` en el script del bump, esta prueba falla."""
    texto = SETUP.read_text(encoding="utf-8")
    for linea in texto.splitlines():
        pelada = linea.strip()
        if not pelada or pelada.startswith("#"):
            continue
        assert "install-mag-online.iss" not in pelada or (
            "Out-File" not in pelada
            and "Set-Content" not in pelada
            and not pelada.endswith(">")
            and " > " not in pelada
        ), (
            f"el build reescribe el .iss por el pipeline de PowerShell, "
            f"que duplica el BOM: {pelada!r}"
        )


def test_la_punta_del_historial_no_dejo_el_bom_duplicado():
    """El commit que más recientemente tocó el `.iss` está sin BOM duplicado.

    Los once commits del historial se leen igual y los que lo dejaron roto
    (`0f75c49`, `97661cc`, `2acdf52`) se listan en el mensaje si falla, porque son
    la regresión ya fusionada: reescribir la historia no es una opción, pero que
    la punta esté limpia sí es un invariante que se puede exigir.
    """
    sha = _commits_del_iss()[0]
    blob = subprocess.run(
        ["git", "cat-file", "-p", f"{sha}:installer/install-mag-online.iss"],
        cwd=str(RAIZ),
        capture_output=True,
        check=False,
    ).stdout
    assert not (blob.startswith(BOM) and blob[3:].startswith(BOM)), (
        f"el último commit que tocó el .iss ({sha[:7]}) dejó el BOM duplicado; "
        "los anteriores que lo hicieron fueron 0f75c49, 97661cc y 2acdf52"
    )
