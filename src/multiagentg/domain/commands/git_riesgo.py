"""Qué formas de `git` ejecutan un programa o destruyen trabajo, leídas sin ejecutarlo.

La regla por defecto `allow git *` dispensaba la confirmación de TODO `git`:
`git config core.fsmonitor RUTA` (y `git status` después) ejecuta esa ruta,
`git -c alias.x='!cmd' x` y `git rebase --exec` lanzan un programa, y `git reset
--hard`, `git clean -fdx` o `git push --force` destruyen trabajo sin remedio
(P-076). El `allow` por defecto es ahora una lista de subcomandos de solo lectura
(`domain.risk.reglas`); esto es la segunda defensa: formas que NINGUNA regla
`allow` dispensa, tampoco la `git *` que ya esté guardada en un `permisos.toml` o
la que escriba el usuario. Se siguen pudiendo ejecutar, pero pidiendo confirmar.

Lo que cubre (las formas del problema y las opciones que convierten una lectura
en una escritura o una ejecución):

- opciones globales que cambian la configuración de esa orden: `-c`,
  `--config-env`, `--exec-path`;
- subcomandos que escriben la configuración o lanzan herramientas: `config`,
  `difftool`, `mergetool`, `hook`, `bisect run`, `submodule foreach`,
  `rebase --exec`/`-x`;
- subcomandos y opciones que destruyen: `reset --hard`, `clean` (salvo `-n`),
  `push` con `--force`, `-f`, `--force-with-lease`, `--delete`, `--mirror`,
  `+refspec` o `:rama`, `filter-branch`, `filter-repo`, `prune`, `gc --prune`,
  `reflog expire|delete`, `update-ref`, `stash drop|clear`, `branch` con `-d`,
  `-D`, `-m`, `-M`, `-c`, `-C`, `-f`, `-u`, `tag -d|-f` y `remote add|remove|
  rename|set-url|prune|update…`;
- opciones que lanzan un programa o escriben un fichero en cualquier subcomando:
  `--upload-pack`, `--receive-pack`, `--exec`, `--ext-diff`, `--extcmd`,
  `--output`, y `-O`/`--open-files-in-pager` de `grep`.

Las opciones largas se comparan también abreviadas (`--out` es `--output` para
git), a partir de cuatro caracteres: un falso positivo solo cuesta una
confirmación.

Lo que NO ve, y no puede ver desde el comando: un `git status` «de solo lectura»
en un repositorio cuyo `.git/config` ya lleva `core.fsmonitor` (o con hooks ya
escritos) ejecuta ese programa; un alias `!` ya guardado en la configuración; un
`git-algo` puesto en el `PATH`. Eso está en el repositorio y no en el comando: se
cierra impidiendo escribir `.git/config` y `.git/hooks` (P-077), no aquí.

Sin efectos: solo lee las palabras que le pasan.
"""

from collections.abc import Iterable

from multiagentg.domain.commands.analisis import Palabra

__all__ = ["riesgo_de_git"]

#: Opciones globales de git cuyo valor va en la palabra siguiente.
_GLOBALES_CON_VALOR = frozenset(
    {"-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}
    | {"--attr-source"}
)
_CONFIG_EN_LINEA = (
    "cambia la configuración para esa orden (`core.fsmonitor`, un alias con «!» o "
    "`core.pager` ejecutan un programa)"
)
_GLOBALES_PELIGROSAS = ("--config-env", "--exec-path")

#: Opciones largas que, en cualquier subcomando, lanzan un programa o escriben un fichero.
_LARGAS_DE_EJECUCION = {
    "--upload-pack": "lanza el programa que se le indica",
    "--receive-pack": "lanza el programa que se le indica",
    "--exec": "lanza el programa que se le indica",
    "--extcmd": "lanza el programa que se le indica",
    "--ext-diff": "lanza el programa de diferencias de la configuración",
    "--open-files-in-pager": "lanza el programa que se le indica",
    "--output": "escribe un fichero",
}
_LARGAS_MINIMAS = 4

#: Subcomandos peligrosos sean cuales sean sus opciones.
_SUBCOMANDOS_PELIGROSOS = {
    "config": "escribe la configuración (`core.fsmonitor`, alias «!» y `hooksPath` "
    "ejecutan programas)",
    "difftool": "lanza una herramienta externa",
    "mergetool": "lanza una herramienta externa",
    "hook": "ejecuta los hooks del repositorio",
    "filter-branch": "reescribe la historia y ejecuta los filtros que se le dan",
    "filter-repo": "reescribe la historia",
    "prune": "borra objetos sin referencia",
    "update-ref": "mueve o borra referencias",
}

#: Subcomandos peligrosos solo con cierto primer operando (`stash drop`, `bisect run`…).
_OPERANDOS_PELIGROSOS = {
    "submodule": ({"foreach"}, "ejecuta un comando en cada submódulo"),
    "bisect": ({"run"}, "ejecuta el programa que se le indica en cada paso"),
    "reflog": ({"expire", "delete"}, "borra entradas del reflog"),
    "stash": ({"drop", "clear"}, "borra lo guardado"),
    "remote": (
        {"add", "remove", "rm", "rename", "set-url", "set-head", "set-branches"}
        | {"prune", "update"},
        "cambia los remotos (una URL `ext::` ejecuta un programa)",
    ),
}

#: Opciones cortas (letras de un grupo como `-fd`) y largas peligrosas por subcomando.
_CORTAS_PELIGROSAS = {
    "rebase": ("x", "lanza el programa que se le indica en cada paso"),
    "push": ("fd", "fuerza o borra en el remoto"),
    "branch": ("dDmMcCfu", "borra, mueve, copia, fuerza o cambia el upstream de ramas"),
    "tag": ("df", "borra o reemplaza etiquetas"),
    "grep": ("O", "lanza el programa que se le indica"),
}
_LARGAS_PELIGROSAS = {
    "rebase": ({"--exec"}, "lanza el programa que se le indica en cada paso"),
    "reset": ({"--hard"}, "descarta los cambios sin guardar"),
    "gc": ({"--prune"}, "borra objetos sin referencia"),
    "push": (
        {"--force", "--force-with-lease", "--force-if-includes", "--delete"}
        | {"--mirror", "--prune"},
        "fuerza o borra en el remoto",
    ),
    "branch": (
        {"--delete", "--move", "--copy", "--force", "--set-upstream-to"}
        | {"--unset-upstream", "--edit-description"},
        "borra, mueve, copia, fuerza o cambia el upstream de ramas",
    ),
    "tag": ({"--delete", "--force"}, "borra o reemplaza etiquetas"),
}


def _es_abreviatura(nombre: str, completas: Iterable[str]) -> bool:
    """True si `nombre` es una de las opciones largas, entera o abreviada."""
    return len(nombre) >= _LARGAS_MINIMAS and any(
        completa.startswith(nombre) for completa in completas
    )


def _subcomando(
    palabras: tuple[Palabra, ...],
) -> tuple[int | None, str | None]:
    """`(posición, motivo)`: dónde está el subcomando, o por qué no se puede saber.

    Se saltan las opciones globales; una global que cambia la configuración de la
    orden se devuelve ya como motivo.
    """
    i = 0
    while i < len(palabras):
        texto = palabras[i].texto
        if texto == "-c" or (texto.startswith("-c") and not texto.startswith("--")):
            return None, f"git -c: {_CONFIG_EN_LINEA}"
        if texto.startswith(_GLOBALES_PELIGROSAS):
            nombre = texto.split("=", 1)[0]
            return None, f"git {nombre}: {_CONFIG_EN_LINEA}"
        if texto in _GLOBALES_CON_VALOR:
            i += 2
            continue
        if texto.startswith("-") and len(texto) > 1:
            i += 1
            continue
        if not palabras[i].literal:
            return None, "git con un subcomando que solo se sabe al ejecutar"
        return i, None
    return None, None


def _opciones(resto: list[str]) -> tuple[set[str], set[str], list[str]]:
    """`(letras de las cortas, nombres de las largas, operandos)` hasta el `--`."""
    cortas: set[str] = set()
    largas: set[str] = set()
    operandos: list[str] = []
    for indice, texto in enumerate(resto):
        if texto == "--":
            operandos.extend(resto[indice + 1 :])
            break
        if texto.startswith("--"):
            largas.add(texto.split("=", 1)[0])
        elif texto.startswith("-") and len(texto) > 1:
            cortas.update(texto[1:])
        else:
            operandos.append(texto)
    return cortas, largas, operandos


def riesgo_de_git(palabras: tuple[Palabra, ...]) -> str | None:
    """Por qué esta orden de git ejecuta un programa o destruye, o None si no se ve.

    Args:
        palabras: Las palabras que siguen a `git`, sin comillas (`Invocacion.palabras`).

    Returns:
        El motivo, empezando por `git …`, para enseñárselo a quien confirma; None
        si la forma no es de las que cubre este módulo (ver su docstring).
    """
    posicion, motivo = _subcomando(palabras)
    if posicion is None:
        return motivo
    subcomando = palabras[posicion].texto
    resto = [palabra.texto for palabra in palabras[posicion + 1 :]]
    cortas, largas, operandos = _opciones(resto)

    if subcomando in _SUBCOMANDOS_PELIGROSOS:
        return f"git {subcomando}: {_SUBCOMANDOS_PELIGROSOS[subcomando]}"
    for largo in sorted(largas):
        if _es_abreviatura(largo, _LARGAS_DE_EJECUCION):
            nombre = next(n for n in _LARGAS_DE_EJECUCION if n.startswith(largo))
            return f"git {subcomando} {largo}: {_LARGAS_DE_EJECUCION[nombre]}"
    if subcomando in _OPERANDOS_PELIGROSOS:
        operandos_peligrosos, causa = _OPERANDOS_PELIGROSOS[subcomando]
        if operandos and operandos[0] in operandos_peligrosos:
            return f"git {subcomando} {operandos[0]}: {causa}"
    if subcomando in _CORTAS_PELIGROSAS:
        letras, causa = _CORTAS_PELIGROSAS[subcomando]
        hallada = sorted(cortas & set(letras))
        if hallada:
            return f"git {subcomando} -{hallada[0]}: {causa}"
    if subcomando in _LARGAS_PELIGROSAS:
        completas, causa = _LARGAS_PELIGROSAS[subcomando]
        for largo in sorted(largas):
            if _es_abreviatura(largo, completas):
                return f"git {subcomando} {largo}: {causa}"
    if subcomando == "push":
        for operando in operandos:
            if operando.startswith(("+", ":")):
                return f"git push {operando}: fuerza o borra en el remoto"
    if subcomando == "clean" and "n" not in cortas and not _es_dry_run(largas):
        return "git clean: borra ficheros sin seguimiento (solo `-n` no borra)"
    return None


def _es_dry_run(largas: set[str]) -> bool:
    return any(
        largo.startswith("--dry") and "--dry-run".startswith(largo) for largo in largas
    )
