"""Tienda de comandos: carga .md, ejecuta shell e incrusta ficheros."""

import json
import re
import subprocess
from pathlib import Path

TOPE_FICHERO = 64 * 1024


def cargar(nombre: str, dirs: list) -> str | None:
    """Primer <nombre>.md encontrado en dirs (orden dado)."""
    if not nombre or "/" in nombre or "\\" in nombre or nombre.startswith("."):
        return None
    for base in dirs:
        ruta = Path(base) / (nombre + ".md")
        try:
            if ruta.is_file():
                return ruta.read_text(encoding="utf-8")
        except OSError:
            continue
    return None


def correr_shell(comando: str, base) -> str:
    """Salida de un bloque !`...` (timeout, sin shell=True)."""
    import shlex

    try:
        partes = shlex.split(comando, posix=False)
    except ValueError as exc:
        return f"(shell inválida: {exc})"
    if not partes:
        return ""
    try:
        salido = subprocess.run(
            partes,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            cwd=str(base),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"(shell falló: {exc})"
    salida = (salido.stdout or "") + (salido.stderr or "")
    return salida.strip()[:8000] or "(sin salida)"


def incrustar(texto: str, base) -> str:
    """Sustituye @rutas por su contenido (con tope y aviso si falta)."""
    from multiagentg.application import comandos as motor

    raiz = Path(base).resolve()
    for ruta in motor.referencias_fichero(texto):
        try:
            destino = (raiz / ruta).resolve()
            if not destino.is_relative_to(raiz):
                raise OSError("fuera del proyecto")
            if not destino.is_file() or destino.stat().st_size > TOPE_FICHERO:
                raise OSError("no incluible")
            contenido = destino.read_text(encoding="utf-8")
        except OSError:
            contenido = f"(falta {ruta})"
        texto = texto.replace("@" + ruta, f"--- {ruta} ---\n{contenido}")
    return texto


def renderizar(plantilla: str, args: list, base) -> str:
    """Prompt final: shell del autor → args → ficheros.

    Solo se ejecutan los bloques que trae la plantilla: se extraen antes de
    sustituir los argumentos, de modo que un argumento con forma de bloque
    queda como texto. Cada bloque sí recibe los argumentos ($1, $ARGUMENTS).
    """
    from multiagentg.application import comandos as motor

    valores = [str(a) for a in args]
    salidas = []
    texto = plantilla
    for bloque in motor.bloques_shell(plantilla):
        salidas.append(correr_shell(motor.sustituir(bloque, valores), base))
        texto = texto.replace("!`" + bloque + "`", f"\x00{len(salidas) - 1}\x00", 1)
    texto = motor.sustituir(texto, valores)
    for i, salida in enumerate(salidas):
        texto = texto.replace(f"\x00{i}\x00", salida, 1)
    return incrustar(texto, base)


def _scripts_del_repo(base: Path) -> list[str]:
    """Comandos útiles declarados por el propio repo, sin ejecutar ninguno."""
    comandos: list[str] = []
    manifiesto = base / "package.json"
    if manifiesto.is_file():
        try:
            scripts = json.loads(manifiesto.read_text(encoding="utf-8")).get(
                "scripts", {}
            )
        except OSError, ValueError, AttributeError:
            scripts = {}
        if isinstance(scripts, dict):
            comandos += [f"npm run {nombre}" for nombre in sorted(scripts)][:8]
    makefile = base / "Makefile"
    if makefile.is_file():
        try:
            texto = makefile.read_text(encoding="utf-8", errors="replace")
        except OSError:
            texto = ""
        objetivos = re.findall(r"^([A-Za-z][\w.-]*)\s*:", texto, re.MULTILINE)
        comandos += [f"make {objetivo}" for objetivo in objetivos[:8]]
    return comandos


def analizar_repo(base) -> dict[str, str]:
    """Perfil del repo para /init: estudiado de sus propios ficheros.

    Stack y verificación por los manifiesto conocidos; estructura por las
    entradas de primer nivel; scripts por los que el repo declara
    (`package.json`, `Makefile`). Nada se ejecuta: es lectura.
    """
    base = Path(base)
    stack, verifica = "desconocido", ""
    scripts_node: list[str] = []
    if (base / "package.json").is_file():
        try:
            manifiesto = json.loads((base / "package.json").read_text(encoding="utf-8"))
        except OSError, ValueError:
            manifiesto = {}
        if isinstance(manifiesto, dict):
            scripts_node = list(manifiesto.get("scripts", {}))
    if (base / "pyproject.toml").is_file():
        stack, verifica = "python", "pytest -q"
    elif (base / "package.json").is_file():
        stack = "node"
        verifica = "npm test" if "test" in scripts_node else "npm run build"
    elif (base / "Cargo.toml").is_file():
        stack, verifica = "rust", "cargo test"
    elif (base / "go.mod").is_file():
        stack, verifica = "go", "go test ./..."
    git = "sí" if (base / ".git").is_dir() else "no"
    try:
        entradas = sorted(
            entry.name + "/" if entry.is_dir() else entry.name
            for entry in base.iterdir()
        )
    except OSError:
        entradas = []
    estructura = ", ".join(entradas[:20]) or "(vacío)"
    scripts = _scripts_del_repo(base)
    return {
        "stack": stack,
        "verifica": verifica,
        "git": git,
        "nombre": base.name or str(base),
        "estructura": estructura,
        "scripts": ", ".join(scripts) if scripts else "(ninguno declarado)",
    }


PLANTILLA_INIT = """# {nombre}

Eres el asistente de este repo ({stack}, git: {git}).

Estructura: {estructura}.
Comandos del repo: {scripts}.

Verificación: `{verifica}`. Tras cada cambio, verifica y no rompas nada.
Responde en español, corto y con evidencia (comando, fichero:línea o log).
"""


def escribir_init(base, texto: str, force: bool = False) -> Path | None:
    """Escribe el perfil en `AGENTS.md`; None si ya existe y no se fuerza."""
    destino = Path(base) / "AGENTS.md"
    if destino.exists() and not force:
        return None
    destino.write_text(texto, encoding="utf-8")
    return destino
