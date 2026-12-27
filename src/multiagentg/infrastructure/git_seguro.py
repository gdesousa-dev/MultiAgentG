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

La carrera entre la lectura y el arranque (P-096): un driver que la config gane
en esos milisegundos no lo anulan esos `-c`, porque su nombre no salió de la
lectura. Para que no corra, su nombre tiene que salir de un sitio que el agente
no pueda reescribir en el hueco: los ficheros de atributos que git va a
consultar, que este proceso lee él mismo (`gitattributes` de la raíz del árbol y
`$GIT_DIR/info/attributes`, con las rutas de `-C`, `--work-tree` o `--git-dir`
del lanzamiento). No se leen con un `git` más: un proceso del agente que esté
reescribiendo `.git/config` en ese hueco hace fallar cualquier `git` que abra la
config (git aborta, y la lectura se quedaría sin nombres), mientras que estos
ficheros los lee Python. Los nombres que salen se fijan inertes en un fichero de
config controlado (`clean`, `smudge` y `process` vacíos con `required=false`),
incluido con `-c include.path=<fichero>`: un include se lee después de
`.git/config`, así que lo que la config del repo gane entre la lectura y el
arranque pierde contra él. El fichero se nombra por el hash de los nombres (uno
por conjunto de nombres, no crece con los lanzamientos, y dos lanzamientos con
los mismos nombres comparten fichero y ruta), se escribe con rename atómico y se
deja de sólo lectura; si no se puede escribir, el lanzamiento sigue con los `-c`
de siempre y esa vuelta se queda con la carrera de antes.

Coste medido (git 2.43, repo pequeño, mediana de 200): `git status` pasa de
2,9 ms a 4,7 ms por el `git config` extra (2,0 ms la lectura sola). Los comandos
que nunca pasan contenido por un filtro (`COMANDOS_SIN_FILTROS`: `rev-parse`,
`remote`, `log`…) no la pagan. La config la puede cambiar el agente entre dos
llamadas, así que no se cachea nada entre llamadas. Los ficheros de atributos se
leen sin lanzar ningún `git` más (dos `open` de este proceso): medido en el
mismo repo, 0,2 ms la lectura de los dos, y `endurecer` entero se queda en los
~35 ms que ya costaba el `git config` de la config (git 2.49, Windows, mediana
de 200).

Límites que quedan: un proceso del agente que reescriba EN EL HUECO un fichero
de atributos sigue pudiendo seleccionar un driver que la config gane en el mismo
hueco (la carrera de antes, ahora hacen falta dos escrituras en vez de una); un
`gitattributes` borrado del árbol pero vivo en el índice git lo lee del índice y
estas lecturas no lo ven; un `.gitattributes` en una subcarpeta no se recoge;
el fichero controlado vive en el temporal del sistema, donde el mismo usuario
podría tocarlo en el hueco; `lfs` se deja pasar a propósito, y un nombre con `"`
o `\\` no se puede fijar en un fichero de config, así que se queda con los `-c`
de siempre (como antes de este cambio).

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
import hashlib
import os
import subprocess
import tempfile
import types
from collections.abc import Sequence

_MARCA = "_mag_git_sin_config_ejecutable"

#: Claves que ejecutan un comando o un fichero del repositorio, con el valor que
#: las apaga. `core.hooksPath` apunta a un sitio sin hooks (`os.devnull`, que git
#: no encuentra como directorio), así que tampoco corren los de `.git/hooks`.
#: Las de transporte (`core.sshCommand`, `credential.helper`, `core.askPass` y
#: `core.gitProxy`) apuntan a un programa: vacías no ejecutan ninguno (P-090).
CLAVES_SIN_EFECTO: tuple[tuple[str, str], ...] = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", os.devnull),
    ("core.sshCommand", ""),
    ("credential.helper", ""),
    ("core.askPass", ""),
    ("core.gitProxy", ""),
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

#: Carpeta, dentro del temporal del sistema, de los ficheros de config
#: controlados que fijan los filtros de los ficheros de atributos (P-096).
_CARPETA_CONTROLADA = "mag-git-seguro"

#: Versión del contenido del fichero controlado: va en el hash del nombre, para
#: que un cambio de formato no se pelee con los ficheros ya escritos.
_VERSION_CONTROLADA = "v1"

#: Caracteres que un nombre de driver no puede llevar para poder escribirse en
#: una sección `[filter "<nombre>"]` (git rechaza `"` y lee `\` como escape).
_NOMBRE_NO_FIJABLE = '"\n\0\\'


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


def _lfs_de_verdad(nombre: str, ordenes: list[str] | None) -> bool:
    """`lfs` con cada orden suya en `LFS_ORDENES`.

    Sin órdenes no hay nada que dejar pasar: con el nombre a secas el agente
    escribiría `filter.lfs.clean=<script>` y volvería a ejecutarlo.
    """
    return (
        nombre == CONTROLADOR_LFS
        and bool(ordenes)
        and all(o in LFS_ORDENES for o in ordenes)
    )


def _leer(argv, posicion, argumentos, cwd=None, env=None):
    """La salida de un `git` de lectura, o None si no se pudo leer.

    Los `git` de lectura llevan las claves apagadas y las opciones de ubicación
    del lanzamiento (`-C`, `--git-dir`, `--work-tree`), así que leen donde va a
    leer el `git` real. Si se cuelga, se rechaza el lanzamiento; si no se puede
    ejecutar o su código no es 0 ni 1, el `git` real fallará igual al leer la
    misma config y se devuelve None (nada que leer).
    """
    lectura = [
        str(argv[0]),
        "--no-pager",
        *prefijo_seguro(),
        *_opciones_de_ubicacion(argv, posicion),
        *argumentos,
    ]
    try:
        salida = subprocess.run(
            lectura,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=_PLAZO_LECTURA_SEG,
        )
    except subprocess.TimeoutExpired as error:
        raise ConfigGitInsegura(
            "git no leyó "
            + " ".join(argumentos)
            + " en "
            + str(_PLAZO_LECTURA_SEG)
            + " s"
        ) from error
    except OSError:
        return None
    if salida.returncode not in (0, 1):
        return None
    return salida.stdout


def conductores_de_la_config(argv, posicion, cwd=None, env=None):
    """{driver: órdenes} de la config efectiva del repo.

    Rechaza con `ConfigGitInsegura` un driver cuyo nombre no se puede apagar con
    un `-c` (git parte `clave=valor` por el primer `=`: medido,
    `-c 'filter.a=b.clean='` no apaga `[filter "a=b"]`, que con `* filter=a=b` se
    ejecuta).
    """
    salida = _leer(
        argv, posicion, ["config", "-z", "--get-regexp", r"^filter\."], cwd, env
    )
    if salida is None:
        return {}
    conductores = _drivers_de_la_config(salida)
    for nombre in conductores:
        if any(c in nombre for c in "=\n\0"):
            raise ConfigGitInsegura(
                "el filtro " + repr(nombre) + " no se puede apagar con -c; "
                "renómbralo en la config del repositorio"
            )
    return conductores


def drivers_de_filtro_a_anular(argv: Sequence, posicion: int, cwd=None, env=None):
    """Los drivers de filtro de la config efectiva que hay que anular, ordenados."""
    return [
        nombre
        for nombre, ordenes in sorted(
            conductores_de_la_config(argv, posicion, cwd, env).items()
        )
        if not _es_de_lfs(nombre, ordenes)
    ]


def _raiz_del_arbol(argv, posicion, cwd) -> str | None:
    """La raíz del árbol de trabajo del lanzamiento, o None si no se puede saber.

    Sale de las opciones de ubicación (`--work-tree`, `-C`) o del `cwd`, que es
    lo que usa git cuando no las lleva.
    """
    opciones = _opciones_de_ubicacion(argv, posicion)
    for i, token in enumerate(opciones):
        if token == "--work-tree":
            return opciones[i + 1]
        if token.startswith("--work-tree="):
            return token.split("=", 1)[1]
        if token == "-C":
            return opciones[i + 1]
    if cwd is None:
        # Sin `cwd` ni opciones de ubicación no se sabe de qué árbol se trata
        # (un `git clone`, por ejemplo, todavía no tiene ninguno).
        return None
    return str(cwd)


def _ficheros_de_atributos(argv, posicion, cwd) -> list[str]:
    """Los ficheros de atributos del repo que se leen sin lanzar ningún `git`.

    El `.gitattributes` de la raíz del árbol y `$GIT_DIR/info/attributes`, que
    es donde están en la práctica todos. Un `.gitattributes` en una subcarpeta
    no se recoge: habría que recorrer el árbol en cada lanzamiento.
    """
    raiz = _raiz_del_arbol(argv, posicion, cwd)
    if raiz is None:
        return []
    rutas = [os.path.join(raiz, ".gitattributes")]
    opciones = _opciones_de_ubicacion(argv, posicion)
    for i, token in enumerate(opciones):
        if token == "--git-dir":
            rutas.append(os.path.join(opciones[i + 1], "info", "attributes"))
        elif token.startswith("--git-dir="):
            rutas.append(os.path.join(token.split("=", 1)[1], "info", "attributes"))
    git_dir = os.path.join(raiz, ".git")
    if os.path.isdir(git_dir):
        rutas.append(os.path.join(git_dir, "info", "attributes"))
    return rutas


def nombres_en_los_atributos(argv, posicion, cwd=None, env=None) -> list[str]:
    """Los drivers que seleccionan los ficheros de atributos del repo, ordenados.

    El nombre de un driver que la config gane en la ventana entre la lectura y el
    arranque no sale de la lectura de la config (P-096): sale de aquí, de los
    ficheros de atributos que git va a consultar. Se leen con Python, no con un
    `git` más: un proceso del agente que esté reescribiendo `.git/config` en ese
    hueco haría fallar la lectura de cualquier `git` (git aborta cuando no puede
    abrir la config, y la lectura se quedaría sin nombres), mientras que estos
    ficheros los lee este proceso.

    Los nombres con `"` o `\\` no se pueden fijar en un fichero de config (git
    rechaza la sección o lee el escape), así que se quedan fuera: esos se siguen
    llevando con los `-c` de siempre.
    """
    nombres: set[str] = set()
    for ruta in _ficheros_de_atributos(argv, posicion, cwd):
        try:
            with open(ruta, encoding="utf-8", errors="replace") as fichero:
                contenido = fichero.read()
        except OSError:
            continue
        for palabra in contenido.split():
            if not palabra.startswith("filter="):
                continue
            nombre = palabra[len("filter=") :]
            if nombre and not any(c in nombre for c in _NOMBRE_NO_FIJABLE):
                nombres.add(nombre)
    return sorted(nombres)


def config_controlada(nombres: Sequence[str]) -> str | None:
    """La ruta del fichero que fija esos drivers inertes, o None si no se pudo.

    `clean`, `smudge` y `process` vacíos con `required=false`: ningún script
    corre, git sale con 0 y el contenido pasa sin transformar (valores medidos
    en el propio módulo). El include se lee después de `.git/config`, así que
    manda sobre lo que la config del repo tenga en el arranque.

    El nombre del fichero es el hash de los nombres: uno por conjunto de
    nombres, no crece con los lanzamientos, y dos lanzamientos con los mismos
    nombres comparten fichero (y ruta, para que `endurecer` siga siendo
    idempotente). La ruta va con `/`: git lee `\\` en los valores de config como
    escape. Si no se puede escribir, se devuelve None y el lanzamiento se queda
    con los `-c` de siempre.
    """
    if not nombres:
        return None
    firma = hashlib.blake2b(
        ("\0".join(nombres) + "\0" + _VERSION_CONTROLADA).encode("utf-8"),
        digest_size=16,
    ).hexdigest()
    cuerpo = "".join(
        '[filter "' + nombre + '"]\n\tclean =\n\tsmudge =\n\tprocess =\n'
        "\trequired = false\n"
        for nombre in nombres
    )
    carpeta = os.path.join(tempfile.gettempdir(), _CARPETA_CONTROLADA)
    ruta = os.path.join(carpeta, firma + ".cfg")
    try:
        os.makedirs(carpeta, exist_ok=True)
        if os.path.exists(ruta):
            with open(ruta, encoding="utf-8") as fichero:
                if fichero.read() == cuerpo:
                    return ruta.replace("\\", "/")
            # El nuestro de antes se dejó de sólo lectura: sin esto el rename de
            # abajo falla en Windows con acceso denegado.
            os.chmod(ruta, 0o644)
        tmp = ruta + "." + str(os.getpid()) + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fichero:
            fichero.write(cuerpo)
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o444)
    except OSError:
        return None
    return ruta.replace("\\", "/")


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

    Los `-c` de filtro salen de la config efectiva leída; los nombres que
    seleccionan los ficheros de atributos del árbol se fijan además en un fichero
    de config controlado incluido con `-c include.path`, para que un driver que
    la config gane entre la lectura y el arranque no corra (P-096).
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
        definidos = conductores_de_la_config(lista, posicion, cwd, env)
        prefijo += prefijo_de_filtros(
            [
                nombre
                for nombre, ordenes in sorted(definidos.items())
                if not _es_de_lfs(nombre, ordenes)
            ]
        )
        fijar = [
            nombre
            for nombre in nombres_en_los_atributos(lista, posicion, cwd, env)
            if not _lfs_de_verdad(nombre, definidos.get(nombre))
        ]
        controlada = config_controlada(fijar)
        if controlada is not None:
            prefijo += ["-c", "include.path=" + controlada]
    return [lista[0], *prefijo, *lista[1:]]


class _SubprocessSeguro(types.ModuleType):
    """El módulo `subprocess` de un módulo del vendor, con sus `git` endurecidos.

    Delega todo en `subprocess` (las excepciones, `PIPE`…) menos `run`, que pasa la
    lista de argumentos por `endurecer` y le da al `git` un entorno sin
    configuración de sistema ni global (P-090): la que escribe el usuario en
    `~/.gitconfig` o `/etc/gitconfig` es justo la que coló los ayudantes y el
    `uploadpack.packObjectsHook` que esta entrada mide.
    """

    def __init__(self, real: types.ModuleType) -> None:
        super().__init__("subprocess")
        self._real = real

    def __getattr__(self, name: str):
        return getattr(self._real, name)

    def run(self, argumentos, *args, **kwargs):
        entorno = _aislar_config(kwargs.get("env"))
        if entorno is not None:
            kwargs["env"] = entorno
        endurecida = endurecer(argumentos, kwargs.get("cwd"), entorno)
        return self._real.run(endurecida, *args, **kwargs)


#: Fichero de configuracion global vacio, escrito una vez: git exige uno que
#: exista, y un fichero vacio no aporta ninguna clave. Va en el temporal del
#: sistema porque este modulo no importa nada del proyecto (su docstring lo
#: dice) y porque la ruta tiene que ser escribible por el servicio.
_CONFIG_GLOBAL_VACIA = os.path.join(tempfile.gettempdir(), "mag-gitconfig-vacio")


def _config_global_vacia() -> str:
    """La ruta del fichero de configuracion global vacio, creandolo si falta."""
    try:
        if not os.path.exists(_CONFIG_GLOBAL_VACIA):
            with open(_CONFIG_GLOBAL_VACIA, "w", encoding="utf-8") as fichero:
                fichero.write("")
    except OSError:
        return os.devnull
    return _CONFIG_GLOBAL_VACIA


def _aislar_config(env=None):
    """El entorno del lanzamiento sin la configuracion global ni de sistema.

    Se conservan el resto de variables (el `PATH`, las del proyecto) y el
    entorno que ya trajera el lanzamiento; si no trae ninguno, no hay nada
    que tocar y se devuelve `None`. Es lo que apaga el
    `uploadpack.packObjectsHook` y los ayudantes que viven en `~/.gitconfig`,
    que ninguna `-c` alcanza porque los lee el `upload-pack` que lanza el
    transporte (P-090).
    """
    if env is None:
        return None
    base = dict(env)
    base["GIT_CONFIG_NOSYSTEM"] = "1"
    base["GIT_CONFIG_GLOBAL"] = _config_global_vacia()
    base.pop("GIT_CONFIG_PARAMETERS", None)
    base.pop("GIT_CONFIG_COUNT", None)
    return base


def _envolver_ejecucion(modulo) -> None:
    """`run_git_command` y `_run_git_probe` lanzan el `git` endurecido (idempotente)."""
    original = modulo._run_git_subprocess
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    def _run_git_subprocess(args, cwd, timeout):
        entorno = _aislar_config(os.environ.copy())
        return original(endurecer(args, cwd, entorno), cwd, timeout)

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
