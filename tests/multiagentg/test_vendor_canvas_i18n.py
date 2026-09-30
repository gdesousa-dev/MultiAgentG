"""Los locales del canvas commiteados son los que generaría `npm run make-i18n`.

Los textos de marca se cambian en `src/i18n/translation.json`; `public/locales`
y `src/i18n/declaration.ts` se derivan de él con `scripts/make-i18n-translations.cjs`
y cada `npm test`, `npm run build` o `npm run make-i18n` los reescribe. Si las
copias commiteadas van por detrás, todo build ensucia `git status` (P-047).

La regla del generador se reproduce aquí en Python para no depender de node: un
mapa `idioma -> clave -> texto` con las claves en el orden del JSON de origen,
serializado con sangría de dos espacios, sin escapar lo que no es ASCII y sin
salto de línea final. Se acepta el contenido con LF o con CRLF (un clon en
Windows con `core.autocrlf` los convierte al hacer checkout).
"""

import json
import shutil
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CANVAS = RAIZ / "vendor" / "agent-canvas"
ESPACIO = "openhands"
CABECERA_DECLARACION = "// this file generate by script, don't modify it manually!!!\nexport enum I18nKey {"


def _por_idioma(canvas: Path) -> dict[str, dict[str, str]]:
    traducciones = json.loads(
        (canvas / "src" / "i18n" / "translation.json").read_text(encoding="utf-8")
    )
    por_idioma: dict[str, dict[str, str]] = {}
    for clave, idiomas in traducciones.items():
        for idioma, texto in idiomas.items():
            por_idioma.setdefault(idioma, {})[clave] = texto
    return por_idioma


def _declaracion(claves: list[str]) -> str:
    cuerpo = "\n".join(f'  {clave} = "{clave}",' for clave in claves)
    return f"{CABECERA_DECLARACION}\n{cuerpo}\n}}\n"


def _leer(ruta: Path) -> str | None:
    if not ruta.is_file():
        return None
    return ruta.read_bytes().decode("utf-8").replace("\r\n", "\n")


def diferencias(canvas: Path) -> list[str]:
    """Cada fichero derivado que no coincide con lo que generaría make-i18n."""
    por_idioma = _por_idioma(canvas)
    locales = canvas / "public" / "locales"
    encontradas = []
    for idioma, mapa in por_idioma.items():
        ruta = locales / idioma / f"{ESPACIO}.json"
        esperado = json.dumps(mapa, indent=2, ensure_ascii=False)
        if _leer(ruta) != esperado:
            encontradas.append(f"public/locales/{idioma}/{ESPACIO}.json")
    previstos = {f"{idioma}/{ESPACIO}.json" for idioma in por_idioma}
    presentes = {
        ruta.relative_to(locales).as_posix()
        for ruta in locales.rglob("*")
        if ruta.is_file()
    }
    encontradas += [f"public/locales/{r} sobra" for r in sorted(presentes - previstos)]
    declaracion = canvas / "src" / "i18n" / "declaration.ts"
    if _leer(declaracion) != _declaracion(list(por_idioma["en"])):
        encontradas.append("src/i18n/declaration.ts")
    return encontradas


def test_los_locales_y_la_declaracion_coinciden_con_translation_json():
    assert diferencias(CANVAS) == []


def _copia_minima(destino: Path) -> Path:
    canvas = destino / "agent-canvas"
    for relativa in ("src/i18n/translation.json", "src/i18n/declaration.ts"):
        (canvas / relativa).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CANVAS / relativa, canvas / relativa)
    shutil.copytree(CANVAS / "public" / "locales", canvas / "public" / "locales")
    return canvas


def test_la_copia_intacta_no_da_diferencias(tmp_path: Path):
    assert diferencias(_copia_minima(tmp_path)) == []


def test_una_copia_con_crlf_no_da_diferencias(tmp_path: Path):
    canvas = _copia_minima(tmp_path)
    for ruta in (canvas / "public" / "locales").rglob("*.json"):
        # Primero a LF: un checkout de Windows ya trae CRLF y quedaría `\r\r\n`.
        lf = ruta.read_bytes().replace(b"\r\n", b"\n")
        ruta.write_bytes(lf.replace(b"\n", b"\r\n"))
    assert diferencias(canvas) == []


def test_un_locale_alterado_se_detecta(tmp_path: Path):
    canvas = _copia_minima(tmp_path)
    ruta = canvas / "public" / "locales" / "es" / f"{ESPACIO}.json"
    ruta.write_text(ruta.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert diferencias(canvas) == ["public/locales/es/openhands.json"]


def test_un_locale_borrado_se_detecta(tmp_path: Path):
    canvas = _copia_minima(tmp_path)
    (canvas / "public" / "locales" / "de" / f"{ESPACIO}.json").unlink()
    assert diferencias(canvas) == ["public/locales/de/openhands.json"]


def test_un_locale_de_mas_se_detecta(tmp_path: Path):
    canvas = _copia_minima(tmp_path)
    sobrante = canvas / "public" / "locales" / "xx" / f"{ESPACIO}.json"
    sobrante.parent.mkdir()
    sobrante.write_text("{}", encoding="utf-8")
    assert diferencias(canvas) == ["public/locales/xx/openhands.json sobra"]


def test_una_traduccion_nueva_sin_regenerar_se_detecta(tmp_path: Path):
    canvas = _copia_minima(tmp_path)
    ruta = canvas / "src" / "i18n" / "translation.json"
    traducciones = json.loads(ruta.read_text(encoding="utf-8"))
    primera = next(iter(traducciones))
    traducciones[primera]["en"] = "texto cambiado en el origen"
    ruta.write_text(json.dumps(traducciones, ensure_ascii=False), encoding="utf-8")
    assert diferencias(canvas) == ["public/locales/en/openhands.json"]
