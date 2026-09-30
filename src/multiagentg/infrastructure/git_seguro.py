"""El git que lanzan mag y el servidor vendido no ejecuta la config del repo (P-077).

Capa: infrastructure, módulo suelto: no importa nada del proyecto, así que lo
pueden usar el montaje del servidor vendido y los lanzadores de git propios
(`mag_api`, `ops_historial`, `reglas`, `postpr` y el CLI) sin ciclos. El vendor
se importa de forma perezosa, así que el módulo se carga y se prueba sin él.
Los lanzadores propios pasan su lista por `endurecer`.

`GET /api/git/changes`, `GET /api/git/diff`, `GET /api/git/commits`, la descarga
del espacio de trabajo (`git read-tree`, `add` y `diff`), el `git init` y el
árbol de trabajo de cada conversación lanzan `git` dentro del repositorio del
agente. El agente escribe en ese repositorio (su `.git/config`, `.git/hooks`,
`.gitattributes`) y en el `~/.gitconfig` del usuario, y git ejecuta comandos que
salen de esa configuración. Medido con git 2.43 y los comandos del vendor, cada
una de estas cosas ejecutó un script sin pasar por la puerta:

- `core.fsmonitor` (con `git status`), los hooks de `.git/hooks` y de un
  `core.hooksPath` propio (`post-index-change` en `status`; `post-checkout` y
  `reference-transaction` en `worktree add`);
- `diff.external`, `diff.<driver>.command` y `diff.<driver>.textconv` (con
  `git diff --binary --cached`, la descarga con `git-delta`);
- `protocol.ext.allow=always` con un remoto `ext::<comando>`, y `core.gitProxy`
  con un remoto `git://` (con `git remote show origin` y `git fetch origin`).

Cada lanzamiento lleva por delante `-c` con los valores que lo apagan, que
mandan sobre cualquier fichero de config, y los comandos que generan un diff
(`diff`, `show`, `log`) llevan además `--no-ext-diff --no-textconv`.

Dónde se engancha, y por qué ahí y no en las variables `GIT_CONFIG_*`: el
entorno de `mag server` lo hereda la terminal del agente, y un `git status` del
propio agente dejaría de respetar los hooks y la config del usuario. Aquí solo
cambian los `git` que lanza el servidor vendido:

- `_run_git_subprocess` de `openhands.sdk.git.utils`, el punto único de
  `run_git_command` (las rutas de git, el `git init`, el árbol de trabajo, la
  resolución de referencias);
- el módulo `subprocess` de `openhands.agent_server.file_router`, que lanza `git`
  directamente en `_create_git_delta`, y el de `openhands.sdk.skills.utils`, que
  lanza `git ls-files` al cargar las skills del espacio de trabajo.

Un `git` nuevo en el vendor que no pase por ahí no queda cubierto en silencio:
`test_vendor_git.py` recorre `vendor/` y falla con cada lanzamiento que no esté
en su lista.

Lo que NO se apaga, porque no hay una clave estática que lo haga sin romper un
uso legítimo o porque el `-c` no llega hasta el proceso que ejecuta (siguen
abiertos):

- los filtros (`filter.<driver>.clean|smudge|process`, que eligen
  `.gitattributes` y el usuario define, como git-lfs), que se ejecutan con
  `git status`, `add` y `worktree add`;
- `credential.helper`, `core.askPass` y `core.sshCommand` (y `~/.ssh/config`), que
  solo corren cuando el repositorio tiene un remoto con el que hablar; vaciarlos
  deja sin credenciales ni ssh a los remotos legítimos (`core.sshCommand=` vacío
  hace fallar `ls-remote` aunque el remoto sea bueno);
- `uploadpack.packObjectsHook` del `~/.gitconfig` con un remoto que es una ruta
  local: lo ejecuta el `git upload-pack` que git lanza sin las claves de `-c`
  (`GIT_CONFIG_PARAMETERS` se borra del entorno del transporte local).
"""

import functools
import os
import types
from collections.abc import Sequence

_MARCA = "_mag_git_sin_config_ejecutable"

#: Claves que ejecutan un comando o un fichero del repositorio, con el valor que
#: las apaga. `core.hooksPath` apunta a un sitio sin hooks (`os.devnull`, que git
#: no encuentra como directorio), así que tampoco corren los de `.git/hooks`.
CLAVES_SIN_EFECTO: tuple[tuple[str, str], ...] = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", os.devnull),
    ("protocol.ext.allow", "never"),
    ("protocol.git.allow", "never"),
)

#: Comandos de git que generan un diff y, con él, ejecutan los programas externos
#: de diff y de conversión a texto que define la config.
COMANDOS_CON_DIFF = frozenset({"diff", "show", "log"})
OPCIONES_DE_DIFF = ("--no-ext-diff", "--no-textconv")

#: Opciones globales de git cuyo valor va en el argumento siguiente.
_CON_VALOR_APARTE = frozenset(
    {
        "-C",
        "-c",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--super-prefix",
        "--config-env",
        "--attr-source",
    }
)


def prefijo_seguro() -> list[str]:
    """Los `-c clave=valor` que se ponen entre `git` y su primer argumento."""
    argumentos: list[str] = []
    for clave, valor in CLAVES_SIN_EFECTO:
        argumentos += ["-c", f"{clave}={valor}"]
    return argumentos


def es_git(argv) -> bool:
    """Verdadero si `argv` es la lista de un comando cuyo ejecutable es git."""
    if not isinstance(argv, (list, tuple)) or not argv:
        return False
    primero = argv[0]
    if not isinstance(primero, (str, os.PathLike)):
        return False
    # Los dos separadores: una ruta de Windows no se parte con `/` en Linux.
    nombre = os.fspath(primero).replace("\\", "/").rsplit("/", 1)[-1]
    return nombre.lower() in {"git", "git.exe"}


def _posicion_del_comando(argv: Sequence) -> int | None:
    """Índice del comando de git (`diff`, `status`…) tras las opciones globales."""
    i = 1
    while i < len(argv):
        token = str(argv[i])
        if token in _CON_VALOR_APARTE:
            i += 2
        elif token.startswith("-"):
            i += 1
        else:
            return i
    return None


def endurecer(argv):
    """La lista de `git` con las claves apagadas por delante (idempotente).

    Lo que no es una lista de git se devuelve tal cual. La lista que llega no se
    modifica.
    """
    if not es_git(argv):
        return argv
    lista = list(argv)
    prefijo = prefijo_seguro()
    if lista[1 : 1 + len(prefijo)] == prefijo:
        return lista
    posicion = _posicion_del_comando(lista)
    if posicion is not None and str(lista[posicion]) in COMANDOS_CON_DIFF:
        lista[posicion + 1 : posicion + 1] = OPCIONES_DE_DIFF
    return [lista[0], *prefijo, *lista[1:]]


class _SubprocessSeguro(types.ModuleType):
    """El módulo `subprocess` de un módulo del vendor, con sus `git` endurecidos.

    Delega todo en `subprocess` (las excepciones, `PIPE`…) menos `run`, que pasa la
    lista de argumentos por `endurecer`.
    """

    def __init__(self, real: types.ModuleType) -> None:
        super().__init__("subprocess")
        self._real = real

    def __getattr__(self, name: str):
        return getattr(self._real, name)

    def run(self, argumentos, *args, **kwargs):
        return self._real.run(endurecer(argumentos), *args, **kwargs)


def _envolver_ejecucion(modulo) -> None:
    """`run_git_command` y `_run_git_probe` lanzan el `git` endurecido (idempotente)."""
    original = modulo._run_git_subprocess
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _run_git_subprocess(args, cwd, timeout):
        return original(endurecer(args), cwd, timeout)

    setattr(_run_git_subprocess, _MARCA, True)
    modulo._run_git_subprocess = _run_git_subprocess


def _envolver_subprocess(modulo) -> None:
    """Las llamadas directas a `subprocess` del módulo endurecen su `git` (idempotente)."""
    if getattr(modulo.subprocess, _MARCA, False):
        return
    propio = _SubprocessSeguro(modulo.subprocess)
    setattr(propio, _MARCA, True)
    modulo.subprocess = propio


def instalar_git_sin_config_ejecutable() -> None:
    """Engancha el `git` del servidor vendido (idempotente).

    Se llama una vez al montar el servidor, con el vendor ya importable.
    """
    import openhands.agent_server.file_router as rutas_de_ficheros
    import openhands.sdk.git.utils as utilidades_de_git
    import openhands.sdk.skills.utils as utilidades_de_skills

    _envolver_ejecucion(utilidades_de_git)
    _envolver_subprocess(rutas_de_ficheros)
    _envolver_subprocess(utilidades_de_skills)
