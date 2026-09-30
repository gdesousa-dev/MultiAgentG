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

Los filtros de `.gitattributes` (`filter.<driver>.clean|smudge|process`) no
tienen una clave fija que los apague: el nombre del driver lo elige el repositorio
y git-lfs necesita los suyos. Medido con git 2.43, sin protección `clean` corre
con `status`, `add` y `diff` (cuando el fichero tiene el mismo tamaño que en el
índice git tiene que limpiarlo para compararlo; con otro tamaño ya sabe que
cambió y no lo ejecuta), `smudge` con `worktree add`, y `process` con las dos
cosas. Por eso cada lanzamiento que puede tocar contenido lee antes la config
efectiva del repo (`git [-C/--git-dir/--work-tree del lanzamiento] config -z
--get-regexp '^filter\\.'`, que no ejecuta nada: ni filtros, ni hooks, ni
fsmonitor) y añade, por cada driver definido que no esté en la lista blanca,
`-c filter.<driver>.clean=`, `.smudge=`, `.process=` y `.required=false`. Los `-c`
mandan sobre cualquier fichero de config. Valores probados (marca en disco si
corre el script):

- vacío sin `required=false`: no corre el script, pero `status`, `add` y
  `worktree add` terminan con 128 (`clean filter 'x' failed`), porque un driver
  `required` que no se puede lanzar aborta;
- `cat` o `true` como orden: no corre el script, pero el protocolo de `process`
  rompe con 128, así que no sirven;
- vacío con `required=false` en los tres: ningún script corre, git sale con 0 y
  el contenido del índice y del árbol nuevo es el del fichero, sin transformar.
  Es el valor elegido.

La lista blanca es `lfs`, y solo si cada orden suya es, carácter a carácter, una
de las que instala git-lfs (`LFS_ORDENES`): con el nombre a secas el agente
escribiría `filter.lfs.clean=<script>` y volvería a ejecutarlo. Con el nombre
`lfs` y otra orden el driver se anula como cualquier otro. No se comprueba que
`git-lfs` sea el binario esperado: se busca en el `PATH` del servidor, que el
agente no controla. Con git-lfs de verdad en la config, sus filtros siguen
corriendo (es lo que se quiere) y `ANULAR_FILTROS` no cambia eso.

Un driver cuyo nombre lleva `=`, salto de línea o NUL no se puede escribir en un
`-c` (git parte `clave=valor` por el primer `=`; medido: `-c 'filter.a=b.clean='`
no apaga `[filter "a=b"]`, que con `* filter=a=b` se ejecuta), así que el
lanzamiento se rechaza con `ConfigGitInsegura` en vez de ir sin protección. Si la
lectura falla (código que no es 0 ni 1, o no se puede lanzar), el `git` real
fallará igual al leer la misma config y sigue sin anular; si se cuelga, se
rechaza.

Coste medido (git 2.43, repo pequeño, mediana de 200): `git status` pasa de
2,9 ms a 4,7 ms por el `git config` extra (2,0 ms la lectura sola). Los comandos
que nunca pasan contenido por un filtro (`COMANDOS_SIN_FILTROS`: `rev-parse`,
`remote`, `log`…) no la pagan. La config la puede cambiar el agente entre dos
llamadas, así que no se cachea nada entre llamadas. Límite que queda: entre la
lectura y el arranque de git pasan unos milisegundos, y un proceso del agente que
reescriba la config en ese hueco puede colar un driver nuevo.

Lo que NO se apaga, porque no hay una clave estática que lo haga sin romper un
uso legítimo o porque el `-c` no llega hasta el proceso que ejecuta (siguen
abiertos):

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
import subprocess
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


#: Si es falso no se anulan los filtros (solo lo apagan las pruebas, para medir lo
#: que ejecutaría git sin la protección).
ANULAR_FILTROS = True

#: Driver de filtros que se deja pasar si, y solo si, cada orden suya es una de las
#: que instala git-lfs (`LFS_ORDENES`).
CONTROLADOR_LFS = "lfs"
LFS_ORDENES = frozenset(
    {
        "git-lfs clean -- %f",
        "git-lfs smudge -- %f",
        "git-lfs smudge --skip -- %f",
        "git-lfs filter-process",
        "git-lfs filter-process --skip",
    }
)

#: Comandos de git que nunca pasan contenido por un filtro: no pagan la lectura de
#: la config. Lo que no esté aquí (`status`, `add`, `diff`, `worktree`, `checkout`,
#: `clone`, `ls-files`…) sí la paga.
COMANDOS_SIN_FILTROS = frozenset(
    {
        "rev-parse",
        "symbolic-ref",
        "for-each-ref",
        "show-ref",
        "rev-list",
        "merge-base",
        "remote",
        "ls-remote",
        "config",
        "log",
        "show",
        "branch",
        "tag",
        "init",
        "version",
    }
)

_VARIABLES_DE_FILTRO = ("clean", "smudge", "process")
_PLAZO_LECTURA_SEG = 15


class ConfigGitInsegura(OSError):
    """La config del repo define un filtro que un `-c` no puede apagar."""


def prefijo_seguro() -> list[str]:
    """Los `-c clave=valor` que se ponen entre `git` y su primer argumento."""
    argumentos: list[str] = []
    for clave, valor in CLAVES_SIN_EFECTO:
        argumentos += ["-c", f"{clave}={valor}"]
    return argumentos


def _opciones_de_ubicacion(argv: Sequence, posicion: int) -> list[str]:
    """Las opciones globales que dicen qué repositorio usa el lanzamiento."""
    conservadas: list[str] = []
    i = 1
    while i < posicion:
        token = str(argv[i])
        if token in ("-C", "--git-dir", "--work-tree"):
            conservadas += [token, str(argv[i + 1])]
            i += 2
        elif token in _CON_VALOR_APARTE:
            i += 2
        else:
            if token.startswith(("--git-dir=", "--work-tree=")):
                conservadas.append(token)
            i += 1
    return conservadas


def _drivers_de_la_config(salida: str) -> dict[str, list[str]]:
    """{driver: órdenes} de `git config -z --get-regexp '^filter\\.'`."""
    drivers: dict[str, list[str]] = {}
    for entrada in salida.split("\0"):
        clave, _, valor = entrada.partition("\n")
        if not clave.startswith("filter."):
            continue
        nombre, _, variable = clave[len("filter.") :].rpartition(".")
        if not nombre:
            continue
        ordenes = drivers.setdefault(nombre, [])
        if variable in _VARIABLES_DE_FILTRO:
            ordenes.append(valor)
    return drivers


def _es_de_lfs(nombre: str, ordenes: list[str]) -> bool:
    return nombre == CONTROLADOR_LFS and all(o in LFS_ORDENES for o in ordenes)


def drivers_de_filtro_a_anular(argv: Sequence, posicion: int, cwd=None, env=None):
    """Los drivers de filtro de la config efectiva que hay que anular, ordenados."""
    lectura = [
        str(argv[0]),
        "--no-pager",
        *_opciones_de_ubicacion(argv, posicion),
        "config",
        "-z",
        "--get-regexp",
        r"^filter\.",
    ]
    try:
        salida = subprocess.run(
            lectura,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=_PLAZO_LECTURA_SEG,
        )
    except subprocess.TimeoutExpired as error:
        raise ConfigGitInsegura(
            "git no leyó la config de filtros en " + str(_PLAZO_LECTURA_SEG) + " s"
        ) from error
    except OSError:
        return []
    if salida.returncode not in (0, 1):
        return []
    anular = []
    for nombre, ordenes in sorted(_drivers_de_la_config(salida.stdout).items()):
        if _es_de_lfs(nombre, ordenes):
            continue
        if any(c in nombre for c in "=\n\0"):
            raise ConfigGitInsegura(
                "el filtro " + repr(nombre) + " no se puede apagar con -c; "
                "renómbralo en la config del repositorio"
            )
        anular.append(nombre)
    return anular


def prefijo_de_filtros(drivers: Sequence[str]) -> list[str]:
    """Los `-c` que dejan sin efecto los filtros de esos drivers."""
    argumentos: list[str] = []
    for nombre in drivers:
        for variable in _VARIABLES_DE_FILTRO:
            argumentos += ["-c", f"filter.{nombre}.{variable}="]
        argumentos += ["-c", f"filter.{nombre}.required=false"]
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


def endurecer(argv, cwd=None, env=None):
    """La lista de `git` con las claves apagadas por delante (idempotente).

    Lo que no es una lista de git se devuelve tal cual. La lista que llega no se
    modifica. `cwd` y `env` son los del lanzamiento: la lectura de los filtros del
    repo se hace donde se hará el `git` (con `-C` en la lista basta).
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
    if (
        ANULAR_FILTROS
        and posicion is not None
        and str(lista[posicion]) not in COMANDOS_SIN_FILTROS
    ):
        drivers = drivers_de_filtro_a_anular(lista, posicion, cwd, env)
        prefijo += prefijo_de_filtros(drivers)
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
        endurecida = endurecer(argumentos, kwargs.get("cwd"), kwargs.get("env"))
        return self._real.run(endurecida, *args, **kwargs)


def _envolver_ejecucion(modulo) -> None:
    """`run_git_command` y `_run_git_probe` lanzan el `git` endurecido (idempotente)."""
    original = modulo._run_git_subprocess
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _run_git_subprocess(args, cwd, timeout):
        return original(endurecer(args, cwd), cwd, timeout)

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
