"""Las sondas de solo lectura que la propia interfaz lanza por la ruta bash.

Agent Canvas no teclea comandos: para pintarse le pregunta al servidor, con
cadenas fijas, qué ficheros hay en el espacio de trabajo, si el repositorio
tiene commits, de qué remoto y rama es y si la CLI de un proveedor tiene la
sesión iniciada. Son lecturas y se repiten cada pocos segundos. Si la puerta de
ejecución las pidiera confirmar, la interfaz se quedaría sin árbol de ficheros
ni información de git con el modo por defecto (`preguntar`).

No se pueden reconocer por estructura: la tubería del listado y el guion de git
(con sustituciones, condicionales y `find`) caen a UNKNOWN en el clasificador,
y dejar pasar toda tubería con `find` o todo guion con `git` abriría la puerta
a escribir ficheros. Por eso se reconocen por texto EXACTO: cualquier carácter de
más —un `;`, una redirección, un salto de línea— y ya no es la sonda. Son cadenas
del código vendido de la interfaz; `tests/multiagentg/test_sondas_ui.py` las
lee de ahí y falla si alguna cambia.
"""

_DIRECTORIOS_EXCLUIDOS = (
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".next",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".turbo",
    ".parcel-cache",
    "target",
)
_TOPE_DE_FICHEROS = 2000

_PODA = " -o ".join(f"-name '{d}' -prune" for d in _DIRECTORIOS_EXCLUIDOS)
_LISTADO_DE_FICHEROS = (
    rf"find . \( {_PODA} \) -o -type f -print 2>/dev/null"
    f" | sort | head -n {_TOPE_DE_FICHEROS}"
)

_GUION_DE_GIT = "\n".join(
    (
        "r=$(git remote get-url origin 2>/dev/null)",
        "b=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)",
        'if [ -z "$r$b" ]; then',
        "n=$(find . -mindepth 2 -maxdepth 4 -name .git 2>/dev/null"
        " | cut -c3- | sed 's|/.git$||' | sort -u)",
        r"""c=$(printf '%s\n' "$n" | grep -c '[^[:space:]]')""",
        'if [ "$c" = "1" ] && [ -n "$n" ]; then',
        'r=$(git -C "$n" remote get-url origin 2>/dev/null)',
        'b=$(git -C "$n" rev-parse --abbrev-ref HEAD 2>/dev/null)',
        "fi",
        "fi",
        r"""printf '%s\n%s' "$r" "$b" """.rstrip(),
    )
)

SONDAS_UI: frozenset[str] = frozenset(
    {
        _LISTADO_DE_FICHEROS,
        "git rev-parse --verify HEAD",
        _GUION_DE_GIT,
        "claude auth status --json",
        "codex login status",
        'test -f "$HOME/.gemini/oauth_creds.json" && echo present || echo absent',
    }
)


def es_sonda_de_ui(comando: str) -> bool:
    """True solo si `comando` es, carácter por carácter, una sonda de la interfaz."""
    return comando in SONDAS_UI
