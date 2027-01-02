"""La puerta de ejecución: permitir, confirmar o denegar ANTES de correr.

Hasta aquí el clasificador de comandos, los modos de permisos, las reglas de
`permisos.toml` y el hook `pre_tool` de `hooks.toml` se guardaban y se mostraban,
pero nada los consultaba antes de ejecutar (P-021). Esta es la decisión que los
cruza, en una sola función pura que usan los dos sitios donde algo se ejecuta:
la ruta bash del servidor vendido y las acciones del agente.

Quién manda sobre quién, de mayor a menor:

1. `deny` no se negocia y vale en todos los modos, `bypass` incluido: el hook
   `pre_tool` en `deny`, el modo de agente `plan` (propone, no ejecuta; solo se
   salva la lectura probada) y una regla de permisos `deny`. Las reglas miran
   lo que el guion lanza y no solo cómo está escrito (`domain.commands.analisis`):
   el texto de cada comando simple, su forma sin comillas, sin la ruta del
   programa y sin asignaciones, y los de dentro de `sh -c '…'`, `pwsh -Command`,
   `cmd /c`, `eval` y de los envoltorios (`sudo`, `env`, `xargs`…). Lo que ni
   así se ve (`$c x`) no se puede negar: por eso no se dispensa (punto 5).
   Las reglas `read` valen también para los ficheros que abre un comando de
   lectura (`cat`, `grep`, `cp`…, ver `_VERBOS_DE_LECTURA`) o una redirección
   `< fichero`, como ya valían para el editor de ficheros, y las `edit` para lo
   que un comando escribe, crea, mueve o borra: los destinos de `>`, `>>`, `2>`,
   `&>`… y los operandos de `cp`, `mv`, `tee`, `sed -i`, `dd of=`, `rm`,
   `Set-Content`… y los de `find -delete`, `tar -x`, `unzip`, `perl -i`, `awk -i
   inplace`, `chmod` y `checkout -- ruta` (`domain.commands.escrituras`, P-078,
   P-091). Si hay alguna regla `edit` deny, `patch` sin fichero y `git apply`
   (los ficheros van en un diff que no se lee) piden confirmar en todos los
   modos, `bypass` incluido, y una regla `allow` no lo dispensa (P-095). Y las rutas
   protegidas del contexto (el `.env` del estado, que lleva el token, y
   `/proc/*/environ`, `cmdline` y `mem`, que lo llevan también, P-075) las
   deniega cualquier comando o herramienta que las nombre, o un comodín del
   shell que pueda expandirse a ellas (`~/.multiagentg/.e*`), diga lo que diga
   `permisos.toml`. Lo relativo se prueba también desde los directorios a los
   que el guion hace `cd` (`cd ~/.multiagentg && cat .env`). Bash no se puede
   cerrar del todo: `python -c`, `node -e` o una variable que solo se expande al
   ejecutar (`cd $D`) leen o escriben lo que esto no ve.
2. Las sondas de solo lectura de la propia interfaz pasan (ver
   `domain.commands.sondas`), salvo lo anterior.
3. El hook `pre_tool` en `ask` (o con un valor que no es allow/deny/ask) pide
   confirmar.
4. El modo de permisos decide con su política y el riesgo del clasificador:
   `preguntar` lo pide siempre, `automatico` solo lo de riesgo HIGH, los
   ficheros secretos y las escrituras fuera del proyecto sin permiso dado, y
   `bypass` nada, salvo un programa que no se ve (`$c x`) cuando hay alguna regla
   `bash` deny: ninguna puede negarlo y se pide confirmar (P-042).
5. Una regla `allow` dispensa la confirmación que el modo pediría, pero solo de
   un comando simple entero (sin lista, tubería, sustitución, redirección ni
   asignaciones), de un programa que se ve, sin operandos que solo se sepan al
   expandir y nunca de uno HIGH: el patrón
   `git *` coincide con `git log; touch x` como texto, y no por eso ese guion
   es «git»; y `*` coincide con `$c x` sin saber qué es `$c`. Una regla `ask`
   no añade nada: es lo que el modo decida (con la base por defecto
   `bash * ask`, `automatico` pediría todo y dejaría de ser un modo). Hay formas
   de `git` que ninguna regla `allow` dispensa, tampoco una `git *` heredada:
   las que ejecutan un programa (`-c`, `config`, `rebase --exec`, `submodule
   foreach`…) o destruyen (`reset --hard`, `clean`, `push --force`…), ver
   `domain.commands.git_riesgo`. `bypass` no pregunta nada, eso también: es lo
   que dice el modo. Lo que la puerta no ve es lo que ya está en el repositorio:
   un `git status` en un `.git/config` con `core.fsmonitor` ejecuta ese programa
   (P-077).

The tools that are neither commands nor paths —an MCP one, for example— are
named with their identity: `mcp:<server>:<tool>`, which `domain.risk.mcp` builds
and which is the name a rule of `permisos.toml` names them with (P-042). A
`deny` rule of that identity denies them in every mode and an `allow` one
dispenses them like the rest; without a rule, they keep depending only on the
modes, on the hook and on whether they declare themselves read-only.

Y una ruta FUERA del proyecto —el espacio de trabajo de la conversación, que es
el proyecto— no se decide con las reglas de dentro: la familia
`external_directory` (`application.external_boundary`) la pregunta o la deniega
por regla, con `~` y `$HOME` expandidos como los expande el shell, y SIN regla
que la permita pregunta: ninguna ruta fuera del proyecto se permite porque sí,
tampoco en `bypass`, que para eso es una familia de seguridad y no una
preferencia. La frontera se mide sobre los ficheros que un comando lee o
escribe y sobre la ruta de las herramientas que la tienen, con la forma
canónica de `gate_rutas`; dentro del proyecto, negocio de siempre.

Sin efectos: recibe la configuración ya leída. Leerla del disco y cortar la
ejecución es de infraestructura.
"""

import glob
import os
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from multiagentg.application.external_boundary import (
    HERRAMIENTA_EXTERNA,
    forma_fuera,
    fuera_del_proyecto,
    regla_externa,
    veredicto_externo,
)
from multiagentg.application.gate_rutas import (
    Variables,
    dispositivo_de_windows,
    es_incierta,
    forma_canonica,
    formas_canonicas,
    formas_para_reglas,
    formas_resueltas,
    governing_rule_among,
    regla_de_ruta,
    regla_que_deniega,
    ruta_protegida_tocada,
)
from multiagentg.domain.agent_profiles import EDIT_NOTHING
from multiagentg.domain.commands import (
    classify_command,
    iter_commands,
    node_text,
    parse_shell_program,
)
from multiagentg.domain.commands.analisis import (
    Analisis,
    Invocacion,
    Palabra,
    analizar_guion,
)
from multiagentg.domain.commands.dangerous import dangerous
from multiagentg.domain.commands.escrituras import (
    destinos_de_copia,
    destinos_de_escritura,
    escribe_sin_destino,
)
from multiagentg.domain.commands.git_riesgo import riesgo_de_git
from multiagentg.domain.commands.sondas import es_sonda_de_ui
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import (
    AgentMode,
    PermissionMode,
    politica_de_permiso,
)
from multiagentg.domain.risk.reglas import (
    REGLAS_DEFECTO,
    Regla,
    names_tool,
    regla_ganadora,
)
from multiagentg.domain.secret_files import (
    FOLDER,
    PROTECTED,
    SECRET,
    Grant,
    is_protected_file,
    is_secret_file,
    leads_to_protected,
)

__all__ = [
    "TOPE_DE_TIMEOUT_MS",
    "Accion",
    "ContextoDePuerta",
    "Decision",
    "ParametrosDeShell",
    "ask_for_work_dir",
    "decidir_comando",
    "decidir_entrada",
    "decidir_herramienta",
    "decidir_recursos",
    "decidir_shell",
    "directorio_de_trabajo",
    "is_plan_file",
    "motivo_de_rechazo",
    "refused_by_name",
]

_HERRAMIENTA_SHELL = "bash"


class Accion(StrEnum):
    PERMITIR = "permitir"
    CONFIRMAR = "confirmar"
    DENEGAR = "denegar"


@dataclass(frozen=True, slots=True)
class Decision:
    """Qué hacer con lo que se quiere ejecutar, el riesgo que se le dio y por qué."""

    accion: Accion
    riesgo: SecurityRisk
    motivo: str
    #: What an "always" to this question would grant; empty when it is not one.
    grants: tuple[Grant, ...] = ()


@dataclass(frozen=True, slots=True)
class ContextoDePuerta:
    """La configuración que gobierna la decisión, ya leída.

    Los valores por defecto son los del producto: `build`, `preguntar`, las
    reglas por defecto y el hook `pre_tool` en `allow`, sin rutas protegidas.
    """

    agente: AgentMode = AgentMode.BUILD
    permiso: PermissionMode = PermissionMode.PREGUNTAR
    reglas: tuple[Regla, ...] = REGLAS_DEFECTO
    #: The rules the system declares, when `reglas` are those of an agent's
    #: definition; None when `reglas` already are the only list. Both are
    #: evaluated and the stricter verdict wins (`_con_el_sistema`).
    reglas_del_sistema: tuple[Regla, ...] | None = None
    pre_tool: str = "allow"
    #: Ficheros o directorios que ningún comando ni herramienta puede nombrar, en
    #: ningún modo y diga lo que diga `permisos.toml`: el `.env` del estado, que
    #: lleva el token de la sesión.
    rutas_protegidas: tuple[str, ...] = ()
    #: `(NOMBRE, valor)` con que se expanden las rutas: `HOME`, `MULTIAGENTG_HOME`…
    variables: Variables = ()
    #: El nombre de un agente que la puerta quiso usar pero que NO está
    #: declarado en `agents.toml`. Con esta marca NADA se permite: es la razón
    #: más alta —por encima del `pre_tool` en `deny`, del modo `plan`, de las
    #: reglas y de las rutas protegidas— y se devuelve antes de mirar nada más.
    agente_no_declarado: str | None = None
    #: The name of the agent whose definition says `disabled`: it is removed at
    #: that configuration level, so it runs with nothing either —same treatment
    #: as `agente_no_declarado`, with its own reason, because "disabled" and
    #: "not declared" are two different things to say to whoever looks.
    agente_deshabilitado: str | None = None
    #: Why the call itself is not one this agent accepts —the wrong kind of
    #: invocation, or a call that does not name a valid one—, or None. Same
    #: treatment as the two above: nothing runs, and this is the reason said.
    invocation_refusal: str | None = None
    #: The maximum number of model steps the declared agent's definition names,
    #: or None when it names none. It is not decided here: what it does lives
    #: with the conversation, whose steps are counted where the gate is applied
    #: (`gate_ejecucion.pasar_por_la_puerta`).
    steps_maximo: int | None = None
    #: The agent profile the product ships that governs here, or None when the
    #: agent is one the user declared or there is no agent at all.
    builtin_profile: str | None = None
    #: The lists of rules that files declare, each on its own, while a shipped
    #: profile governs. `reglas` then ends with the rules of the profile, and the
    #: last match would let them open what the user closed: a `deny` that wins in
    #: any of these lists is final, before any rule or exception of the profile.
    declared_lists: tuple[tuple[Regla, ...], ...] = ()
    #: The `ask` rules that are honoured as a confirmation. Any other `ask` leaves
    #: the question to the permission mode, and a read would run unasked in
    #: `automatico`. `bypass` asks nothing, these included.
    confirming_rules: tuple[Regla, ...] = ()
    #: What the `plan` execution lets through although it is not a read, by the
    #: name its permission rules use. The rules still decide it.
    plan_exempt: frozenset[str] = frozenset()
    #: Where the shipped `plan` profile keeps its files, absolute, with links
    #: resolved and `/`, or None when it does not govern. Editing a file inside is
    #: the one write that profile has; the rules still decide it.
    plan_directory: str | None = None
    #: Why the configuration in force cannot be read, or None. With it NOTHING is
    #: allowed, ahead of every other reason: a default standing in for what the
    #: user or the administrator declared could allow what they forbade.
    configuracion_ilegible: str | None = None
    #: The readings that decide in the place of this one, when a project's `.mag/`
    #: declares something: the project's first, then what governs without it. The
    #: strictest verdict wins (`_sin_aflojar`, ADR-0086), so a project only adds
    #: limits. The modes, the hook and the step cap here are the strictest ones.
    topes: tuple["ContextoDePuerta", ...] = ()
    #: What the reason of a decision says when another reading than the first one
    #: of `topes` made it stricter.
    motivo_del_tope: str = "the project's .mag/ does not lift it"
    #: The limits of the agent in force that are looser than the user's own, and
    #: are held back for that. It decides nothing: it is what a report says.
    retenido: tuple[str, ...] = ()

    #: The lists somebody wrote (files and agent declarations), each one apart:
    #: an `ask` in one of them is asked in `automatico` too.
    written_rules: tuple[tuple[Regla, ...], ...] = ()
    #: A tool of the default set (spec 043): in `automatico` it asks for nothing
    #: but a written `ask` rule and the `pre_tool` hook.
    only_dangerous_asks: bool = False
    #: What the user answered "always" to: secret files and outside folders.
    granted: tuple[Grant, ...] = ()

    def rule_lists(self) -> tuple[tuple[Regla, ...], ...]:
        """Every list a `deny` may win in: the rules in force, the declared and
        the system's; with `topes`, those of every reading.
        """
        if self.topes:
            return tuple(lista for tope in self.topes for lista in tope.rule_lists())
        sistema = self.reglas_del_sistema
        propias = (self.reglas, *self.declared_lists)
        return propias if sistema is None else (*propias, sistema)

    def denies_something_of(self, herramienta: str) -> bool:
        """Whether some `deny` rule is about this tool, whatever its pattern."""
        return any(
            regla.veredicto == "deny" and names_tool(regla, herramienta)
            for reglas in self.rule_lists()
            for regla in reglas
        )


@dataclass(frozen=True, slots=True)
class _Analisis:
    candidatos: tuple[str, ...]
    simple: str | None
    #: Algo del guion solo se sabe al ejecutar: ninguna regla `allow` lo dispensa.
    incierto: bool
    guion: Analisis


def _comando_simple(comando: str) -> str | None:
    """El texto del comando cuando el guion ENTERO es uno solo y sin nada alrededor."""
    try:
        programa = parse_shell_program(comando)
    except UnicodeEncodeError:
        return None
    comandos = tuple(iter_commands(programa))
    raiz = programa.parse_result.tree.root_node.named_children
    if (
        not programa.parse_result.has_error
        and len(comandos) == 1
        and len(raiz) == 1
        and raiz[0].type == "command"
        and not comandos[0].assignments
        and not comandos[0].has_error
    ):
        return node_text(programa, comandos[0].node)
    return None


def _analizar(comando: str) -> _Analisis:
    """Los textos contra los que se prueban las reglas y el comando simple entero.

    `candidatos` lleva la cadena completa y, por cada comando simple que lanza
    el guion —también los de dentro de `$( )`, de las tuberías, de los guiones
    de `sh -c` y de los envoltorios—, su texto y su forma sin comillas, sin ruta
    de programa, sin asignaciones y sin redirecciones. `simple` es el texto del
    comando cuando el guion ENTERO es uno solo y sin nada alrededor: el único
    caso en que una regla `allow` vale.
    """
    guion = analizar_guion(comando)
    candidatos: list[str] = [comando]
    for invocacion in guion.invocaciones:
        candidatos.append(invocacion.original)
        if invocacion.canonico is not None:
            candidatos.append(invocacion.canonico)
    return _Analisis(
        tuple(dict.fromkeys(candidatos)),
        _comando_simple(comando),
        guion.dinamico,
        guion,
    )


def _regla_que_deniega(reglas: tuple[Regla, ...], analisis: _Analisis):
    for candidato in analisis.candidatos:
        ganadora = regla_ganadora(reglas, _HERRAMIENTA_SHELL, candidato)
        if ganadora is not None and ganadora.veredicto == "deny":
            return candidato, ganadora
    return None


#: Verbos que abren sus operandos para leerlos, copiarlos o cargarlos: a sus
#: ficheros les valen las reglas `read` de `permisos.toml`, como al editor.
_VERBOS_DE_LECTURA = frozenset(
    {"cat", "tac", "nl", "head", "tail", "wc", "less", "more", "most", "bat", "batcat"}
    | {"view", "vi", "vim", "nvim", "nano", "emacs", "od", "xxd", "hexdump", "strings"}
    | {"base64", "sort", "uniq", "cut", "paste", "diff", "cmp", "comm", "fold"}
    | {"grep", "egrep", "fgrep", "rg", "ag", "ack", "sed", "awk", "gawk", "mawk"}
    | {"jq", "yq", "cp", "mv", "scp", "rsync", "source", ".", "type", "get-content"}
    | {"gc", "select-string", "sls", "findstr", "copy-item", "copy", "move-item"}
)
#: De estos la primera palabra que no es una opción es el patrón, el filtro o el
#: guion, no un fichero (`grep '.env' src` busca el texto `.env`), salvo que el
#: patrón venga por una opción (`-e`, `-f`).
_VERBOS_CON_PATRON = frozenset(
    {"grep", "egrep", "fgrep", "rg", "ag", "ack", "sed", "awk", "gawk", "mawk"}
    | {"jq", "yq", "select-string", "sls", "findstr"}
)
_OPCIONES_DE_PATRON = ("-e", "-f", "--regexp", "--file")


def _operandos_de_lectura(invocacion: Invocacion) -> tuple[Palabra, ...]:
    programa = (invocacion.programa or "").lower()
    if programa not in _VERBOS_DE_LECTURA:
        return ()
    palabras = invocacion.palabras
    if programa in _VERBOS_CON_PATRON and not any(
        palabra.texto.startswith(_OPCIONES_DE_PATRON) for palabra in palabras
    ):
        for indice, palabra in enumerate(palabras):
            if not palabra.texto.startswith("-"):
                return palabras[:indice] + palabras[indice + 1 :]
    return palabras


def _palabras_de_lectura(guion: Analisis) -> tuple[Palabra, ...]:
    """Los ficheros que el guion lee: operandos de lectura y destinos de `< fichero`."""
    operandos = (
        palabra
        for invocacion in guion.invocaciones
        for palabra in _operandos_de_lectura(invocacion)
    )
    return (*operandos, *guion.lecturas)


#: Salidas que no son ficheros del usuario: `2>/dev/null` no cae bajo una regla `edit`.
_DISPOSITIVOS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"})
_DISPOSITIVOS |= frozenset({"nul", "$null"})


def _palabras_de_escritura(guion: Analisis) -> tuple[Palabra, ...]:
    """Los ficheros que el guion escribe, crea, mueve o borra.

    Los operandos de escritura de `cp`, `tee`, `sed -i`, `dd of=`… (ver
    `domain.commands.escrituras`) y los destinos de las redirecciones de salida,
    salvo los dispositivos (`/dev/null`).
    """
    operandos = (
        palabra
        for invocacion in guion.invocaciones
        for palabra in destinos_de_escritura(invocacion)
    )
    redirigidas = (
        palabra
        for palabra in guion.escrituras
        if palabra.texto.casefold() not in _DISPOSITIVOS
    )
    return (*operandos, *redirigidas)


def _todas_las_palabras(guion: Analisis) -> Iterator[Palabra]:
    for invocacion in guion.invocaciones:
        yield from invocacion.palabras
    yield from guion.lecturas
    yield from guion.escrituras
    yield from _palabras_de_escritura(guion)


#: Los comandos que cambian el directorio desde el que se leen las rutas relativas.
_CAMBIAN_DE_DIRECTORIO = frozenset({"cd", "chdir", "pushd", "set-location", "sl"})
#: `/d` de `cd /d C:\ruta` en cmd: una opción, no el destino.
_OPCION_DE_CMD = re.compile(r"/[A-Za-z]")


def _directorios(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str | None, ...]:
    """El `cwd` y los directorios a los que el guion hace `cd`, en ese orden.

    `cd ~/.multiagentg && cat .env` lee el token aunque `.env` no sea una ruta
    protegida desde el `cwd`: lo relativo se prueba desde cada uno. No se sigue el
    flujo (una rama, un subshell o un `cd` que no se ejecuta cuentan igual: se
    prefiere un falso positivo) ni un destino que solo se sabe al expandir (`cd $D`).
    """
    directorios: list[str | None] = [cwd]
    actual = cwd
    for invocacion in guion.invocaciones:
        if (invocacion.programa or "").lower() not in _CAMBIAN_DE_DIRECTORIO:
            continue
        destinos = [
            palabra
            for palabra in invocacion.palabras
            if (not palabra.texto.startswith("-") or palabra.texto == "-")
            and not _OPCION_DE_CMD.fullmatch(palabra.texto)
        ]
        destino = destinos[0] if destinos else Palabra("~", True)
        if destino.texto == "-":
            continue
        previo = actual
        for forma in destino.formas:
            resuelto = forma_canonica(forma, contexto.variables, previo)
            if resuelto and not es_incierta(resuelto):
                directorios.append(resuelto)
                actual = resuelto
    return tuple(dict.fromkeys(directorios))


def directory_after(
    comando: str, contexto: ContextoDePuerta, start: str | None
) -> str | None:
    """Where the shell is left by a command run in `start`: its last `cd`."""
    actual = start
    for invocacion in analizar_guion(comando).invocaciones:
        if (invocacion.programa or "").lower() in _CAMBIAN_DE_DIRECTORIO:
            alone = replace(analizar_guion(""), invocaciones=(invocacion,))
            actual = _directorios(alone, contexto, actual)[-1]
    return actual


def _ruta_protegida(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str, str] | None:
    """`(palabra, ruta protegida)` si algún comando del guion nombra una ruta protegida."""
    if not contexto.rutas_protegidas:
        return None
    for directorio in _directorios(guion, contexto, cwd):
        for palabra in _todas_las_palabras(guion):
            for forma in palabra.formas:
                protegida = ruta_protegida_tocada(
                    forma,
                    contexto.rutas_protegidas,
                    contexto.variables,
                    directorio,
                    comodin=not palabra.literal,
                )
                if protegida is not None:
                    return forma, protegida
    return None


def _regla_que_deniega_a(
    herramienta: str,
    guion: Analisis,
    palabras: tuple[Palabra, ...],
    contexto: ContextoDePuerta,
    cwd: str | None,
) -> tuple[str, Regla] | None:
    for directorio in _directorios(guion, contexto, cwd):
        for palabra in palabras:
            for forma in palabra.formas:
                hallada = regla_que_deniega(
                    herramienta,
                    forma,
                    contexto.reglas,
                    contexto.variables,
                    directorio,
                    (cwd,) if cwd and directorio != cwd else (),
                )
                if hallada is not None:
                    return hallada
    return None


def _lectura_denegada(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str, Regla] | None:
    palabras = _palabras_de_lectura(guion)
    return _regla_que_deniega_a("read", guion, palabras, contexto, cwd)


#: Las herramientas cuya entrada es una ruta de fichero: las que la frontera
#: externa mide. Las demás (la identidad de una MCP, la pregunta, la URL de la
#: web) no tienen ruta que medir.
_HERRAMIENTAS_DE_RUTA = ("read", "edit")


def _frontera_de_herramienta(
    recurso: tuple[str, str] | None, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str, str] | None:
    """`(veredicto, motivo)` si la ruta del recurso cae fuera del proyecto.

    `allow` no vuelve: permitida la frontera, mandan las reglas de siempre y el
    modo sobre esa ruta como sobre cualquier otra. Lo que vuelve es lo que
    frena: `deny`, que niega la acción en todos los modos, y `ask`, que pide
    confirmar aunque el modo no pediría nada —el defecto de la familia
    `external_directory` es preguntar, no permitir—.
    """
    if not recurso or recurso[0] not in _HERRAMIENTAS_DE_RUTA:
        return None
    fuera = {
        veredicto_externo(contexto.reglas, canonica, contexto.variables): canonica
        for canonica in formas_canonicas(
            recurso[1], contexto.variables, cwd, literal=True
        )
        if fuera_del_proyecto(canonica, cwd)
    }
    if "deny" in fuera:
        canonica = fuera["deny"]
        regla = regla_externa(contexto.reglas, canonica, contexto.variables)
        return (
            "deny",
            f"una regla de permisos deniega «{recurso[1]}» fuera del proyecto "
            f"(external_directory {regla.patron if regla else '*'})",
        )
    if "ask" not in fuera:
        return None
    return (
        "ask",
        f"«{recurso[1]}» cae fuera del proyecto y ninguna regla "
        "external_directory lo permite: se pide confirmar",
    )


def _frontera_del_guion(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str, str] | None:
    """`(veredicto, motivo)` de la frontera externa de un guion, si frena.

    Se mide sobre los mismos operandos sobre los que ya mandan las reglas
    `read` y `edit` —lo que el guion lee y lo que escribe—, y desde cada
    directorio al que hace `cd`, que es desde donde se lee lo relativo. Gana el
    veredicto más estricto: un `deny` de la familia no lo deja pasar un `allow`
    de otro operando. Sin `cwd` no hay proyecto que comparar y la frontera no
    decide.
    """
    if not cwd:
        return None
    palabras = (*_palabras_de_lectura(guion), *_palabras_de_escritura(guion))
    preguntar: str | None = None
    for directorio in _directorios(guion, contexto, cwd):
        for palabra in palabras:
            for forma in palabra.formas:
                canonica, fuera = forma_fuera(
                    forma, contexto.variables, directorio, cwd
                )
                if not fuera:
                    continue
                veredicto = veredicto_externo(
                    contexto.reglas, canonica, contexto.variables
                )
                if veredicto == "deny":
                    regla = regla_externa(contexto.reglas, canonica, contexto.variables)
                    return (
                        "deny",
                        f"una regla de permisos deniega «{forma}» fuera del "
                        f"proyecto (external_directory {regla.patron if regla else '*'})",
                    )
                if veredicto != "allow" and preguntar is None:
                    preguntar = (
                        f"«{forma}» cae fuera del proyecto y ninguna regla "
                        "external_directory lo permite: se pide confirmar"
                    )
    if preguntar is None:
        return None
    return "ask", preguntar


def _escritura_denegada(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str, Regla] | None:
    palabras = _palabras_de_escritura(guion)
    return _regla_que_deniega_a("edit", guion, palabras, contexto, cwd)


def _command_denied_by_rules(
    analisis: _Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> str | None:
    """Why the rules of the context deny a command, or None when none does.

    The command itself, what it reads, what it writes and what of it falls
    outside the project, in that order.
    """
    negada = _regla_que_deniega(contexto.reglas, analisis)
    if negada is not None:
        candidato, regla = negada
        return f"una regla de permisos deniega «{candidato}» (bash {regla.patron})"
    lectura = _lectura_denegada(analisis.guion, contexto, cwd)
    if lectura is not None:
        return (
            f"una regla de permisos deniega leer «{lectura[0]}» "
            f"(read {lectura[1].patron})"
        )
    escritura = _escritura_denegada(analisis.guion, contexto, cwd)
    if escritura is not None:
        return (
            f"una regla de permisos deniega escribir «{escritura[0]}» "
            f"(edit {escritura[1].patron})"
        )
    frontera = _frontera_del_guion(analisis.guion, contexto, cwd)
    if frontera is not None and frontera[0] == "deny":
        return frontera[1]
    return None


def _read_to_confirm(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> str | None:
    """Why a command that reads asks first, by a confirming rule, or None."""
    if not contexto.confirming_rules or contexto.permiso == PermissionMode.BYPASS:
        return None
    for directorio in _directorios(guion, contexto, cwd):
        for palabra in _palabras_de_lectura(guion):
            for forma in palabra.formas:
                motivo = _confirmed_read(forma, contexto, directorio, cwd)
                if motivo is not None:
                    return motivo
    return None


def _confirmed_read(
    ruta: str, contexto: ContextoDePuerta, cwd: str | None, proyecto: str | None
) -> str | None:
    """Why reading this path asks first, by a confirming rule, or None."""
    hallada = governing_rule_among(
        "read",
        ruta,
        contexto.reglas,
        contexto.confirming_rules,
        contexto.variables,
        cwd,
        (proyecto,) if proyecto and proyecto != cwd else (),
    )
    if hallada is None:
        return None
    return f"reading «{hallada[0]}» asks first (read {hallada[1].patron})"


def _ruta_incierta(
    palabras: tuple[Palabra, ...], contexto: ContextoDePuerta, cwd: str | None
) -> bool:
    return any(
        not palabra.literal
        and any(
            es_incierta(forma_canonica(forma, contexto.variables, cwd))
            for forma in palabra.formas
        )
        for palabra in palabras
    )


def _lectura_incierta(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> bool:
    """True si un comando de lectura abre algo que solo se sabe al expandir."""
    return _ruta_incierta(_palabras_de_lectura(guion), contexto, cwd)


def _escritura_incierta(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None
) -> bool:
    """True si un comando escribe algo cuya ruta solo se sabe al expandir."""
    return _ruta_incierta(_palabras_de_escritura(guion), contexto, cwd)


def _diff_opaco(guion: Analisis, contexto: ContextoDePuerta) -> bool:
    """True si el guion aplica un diff sin saber qué ficheros toca y hay `edit` deny.

    `patch -p1 < d.diff` y `git apply d.diff` escriben lo que dice el diff, que la
    puerta no lee: con una regla `edit … deny no se puede asegurar que no la rompan.
    """
    return contexto.denies_something_of("edit") and any(
        escribe_sin_destino(invocacion) for invocacion in guion.invocaciones
    )


def _programa_opaco(guion: Analisis, contexto: ContextoDePuerta) -> bool:
    """True si el guion lanza algo que no se lee y hay reglas `bash` deny.

    `$c -rf x` no lo niega `rm *`: qué es `$c` solo se sabe al ejecutar, y en un
    modo que no pregunta nada la regla deny quedaba hueca (P-042, decisión del
    agente: confirmar, la opción recomendada y la más conservadora). Sin reglas
    bash deny no hay nada que esquivar. Para dejarlo pasar, basta devolver False.
    """
    return guion.dinamico and contexto.denies_something_of(_HERRAMIENTA_SHELL)


def _riesgo_de_git(guion: Analisis) -> str | None:
    """Por qué un `git` del guion ejecuta un programa o destruye, si se ve."""
    for invocacion in guion.invocaciones:
        if (invocacion.programa or "").lower() == "git":
            motivo = riesgo_de_git(invocacion.palabras)
            if motivo is not None:
                return motivo
    return None


#: What `mag mcp` does to the user's servers. `list` only reads them.
_MCP_CHANGES = frozenset({"add", "remove", "auth", "logout"})

#: What of `mag service` prints the credentials of the server it starts.
_SERVICE_STARTS = frozenset({"start", "restart"})

#: Product verbs that hand out credentials or take them from the caller (P-132).
_CREDENTIAL_VERBS: tuple[tuple[str, ...], ...] = (
    ("pair",),
    ("claves", "crear"),
    ("server",),
)


def _is_this_product(word: str) -> bool:
    """Whether `word` names the CLI: the program, or its module after `-m`."""
    name = word.removeprefix("-m").replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1"):
        name = name.removesuffix(suffix)
    return name in ("mag", "multiagentg") or name.startswith("multiagentg.")


def _runs_of_this_product(
    guion: Analisis, command: str, actions: frozenset[str]
) -> bool:
    """Whether a command of the script runs one of `actions` of `mag <command>`."""
    for invocation in guion.invocaciones:
        words = [invocation.programa or "", *(w.texto for w in invocation.palabras)]
        for index, word in enumerate(words):
            rest = words[index + 1 :]
            if (
                _is_this_product(word)
                and command in rest
                and not actions.isdisjoint(rest[rest.index(command) + 1 :])
            ):
                return True
    return False


def _runs_credential_verb(guion: Analisis) -> tuple[str, ...] | None:
    """Whether a command runs a root verb of `mag` that hands out credentials."""
    for invocation in guion.invocaciones:
        words = [invocation.programa or "", *(w.texto for w in invocation.palabras)]
        for index, word in enumerate(words):
            if not _is_this_product(word):
                continue
            rest = [w.lower() for w in words[index + 1 :] if not w.startswith("-")]
            for verb in _CREDENTIAL_VERBS:
                if tuple(rest[: len(verb)]) == verb:
                    return verb
    return None


def _negativa_de_agente(
    contexto: ContextoDePuerta, riesgo: SecurityRisk
) -> Decision | None:
    """La negativa de todo, o None, si el contexto no es de un agente ausente.

    A configuration that cannot be read refuses everything too.

    Un agente que se quiere usar pero no está declarado en `agents.toml` no corre
    con nada: ni con los permisos por defecto, que serían más de lo que su
    definición habría declarado. Es la razón más alta de la puerta (P-125). Uno
    que SÍ está declarado pero con `disabled` tampoco: su propio nivel de
    configuración lo retiró, y el motivo lo dice con su palabra para que
    «deshabilitado» no se lea como «no existe».
    """
    if contexto.configuracion_ilegible is not None:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            "the configuration cannot be read, so nothing runs: "
            f"{contexto.configuracion_ilegible}",
        )
    if contexto.agente_deshabilitado is not None:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"el agente {contexto.agente_deshabilitado!r} está deshabilitado en "
            "su definición: no se ejecuta nada con él",
        )
    if contexto.invocation_refusal is not None:
        return Decision(Accion.DENEGAR, riesgo, contexto.invocation_refusal)
    if contexto.agente_no_declarado is None:
        return None
    return Decision(
        Accion.DENEGAR,
        riesgo,
        f"el agente {contexto.agente_no_declarado!r} no está declarado en "
        "agents.toml: no se ejecuta nada sin su definición",
    )


def motivo_de_rechazo(contexto: ContextoDePuerta) -> str | None:
    """Why this context runs nothing at all, or None when it decides per action."""
    negativa = _negativa_de_agente(contexto, SecurityRisk.UNKNOWN)
    return None if negativa is None else negativa.motivo


def _sin_aflojar(
    contexto: ContextoDePuerta, decidir: Callable[[ContextoDePuerta], Decision]
) -> Decision:
    """The strictest decision of the readings in `topes`.

    They are decided apart, each with its own rules and mode, so the exceptions
    the user makes inside their own denials stay exceptions, and a rule of a
    project is not read as an answer to a question of the user.
    """
    decisiones = [decidir(tope) for tope in contexto.topes]
    estricta = max(decisiones, key=lambda decision: _ORDEN[decision.accion])
    if estricta.accion is decisiones[0].accion:
        return decisiones[0]
    return replace(
        estricta,
        motivo=f"{estricta.motivo}; {contexto.motivo_del_tope}",
    )


#: What the system says of a path outside the project when it declares no rule
#: about it: nothing. Without it, that family's default would count as an `ask`.
_SIN_FRONTERA = Regla(HERRAMIENTA_EXTERNA, "*", "allow")


def _con_el_sistema(
    contexto: ContextoDePuerta,
    decidir: Callable[[ContextoDePuerta], Decision],
    *,
    pregunta: bool = True,
) -> Decision:
    """The decision of an agent's definition, no looser than the system's rules.

    The two lists are evaluated apart and the stricter verdict wins, so the
    exceptions of each one stay in its own order: joining them would let the
    system's `ask *` soften a `deny` of the definition, or lift the system's own
    `allow`. What the system denies is denied and what one of its `ask` rules
    matches is confirmed, whatever the definition's rules and mode say; what it
    allows, or says nothing about, the definition decides.

    `bypass` leaves the rules alone with the decision. An `ask` rule adds
    nothing to a decision, so the second reading turns each one into a `deny`:
    it stops exactly what the rule matches. `pregunta` turns that reading off.
    """
    sistema = contexto.reglas_del_sistema or ()
    solo = replace(contexto, reglas_del_sistema=None)
    propia = decidir(solo)
    if propia.accion is Accion.DENEGAR:
        return propia
    base = replace(solo, permiso=PermissionMode.BYPASS)
    negada = decidir(replace(base, reglas=(_SIN_FRONTERA, *sistema)))
    if negada.accion is Accion.DENEGAR:
        return negada
    if propia.accion is Accion.CONFIRMAR or not pregunta:
        return propia
    frenan = tuple(
        replace(regla, veredicto="deny") if regla.veredicto == "ask" else regla
        for regla in sistema
    )
    pedida = decidir(replace(base, reglas=(_SIN_FRONTERA, *frenan)))
    if pedida.accion is Accion.PERMITIR:
        return propia
    return Decision(
        Accion.CONFIRMAR,
        propia.riesgo,
        "the system's permission rules ask to confirm this, and the definition "
        "of an agent does not lift them",
    )


def decidir_comando(
    comando: str,
    contexto: ContextoDePuerta,
    cwd: str | None = None,
    *,
    declared: SecurityRisk = SecurityRisk.UNKNOWN,
    shell_dir: str | None = None,
) -> Decision:
    """Qué hacer con un comando de shell antes de ejecutarlo.

    `cwd` es el directorio donde correrá, si se sabe: con él, las rutas relativas
    de los operandos se comparan con las reglas y las rutas protegidas como
    absolutas. `declared` is the risk the model gave the action: a HIGH one asks
    in `automatico`, and changes nothing elsewhere. `shell_dir` is where the
    terminal is after an earlier `cd`: secret files and outside writes are
    looked for from there, and `cwd` stays the project.
    """

    def con(uno: ContextoDePuerta) -> Decision:
        return decidir_comando(
            comando, uno, cwd, declared=declared, shell_dir=shell_dir
        )

    if contexto.topes:
        return _sin_aflojar(contexto, con)
    sonda = es_sonda_de_ui(comando)
    if contexto.reglas_del_sistema is not None:
        return _con_el_sistema(contexto, con, pregunta=not sonda)
    riesgo = SecurityRisk.LOW if sonda else classify_command(comando)
    if not sonda and dangerous(comando) is not None:
        riesgo = SecurityRisk.HIGH
    if (
        declared == SecurityRisk.HIGH
        and contexto.permiso == PermissionMode.AUTOMATICO
        and contexto.agente != AgentMode.PLAN
    ):
        riesgo = SecurityRisk.HIGH

    negativa = _negativa_de_agente(contexto, riesgo)
    if negativa is not None:
        return negativa
    if contexto.pre_tool == "deny":
        return Decision(Accion.DENEGAR, riesgo, "el hook pre_tool está en deny")
    if contexto.agente == AgentMode.PLAN and riesgo != SecurityRisk.LOW:
        return Decision(Accion.DENEGAR, riesgo, _plan_refusal(contexto))
    analisis = _analizar(comando)
    guion = analisis.guion
    protegida = _ruta_protegida(guion, contexto, cwd)
    if protegida is not None:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"«{protegida[0]}» es una ruta protegida ({protegida[1]}): "
            "ningún comando la toca",
        )
    for reglas in contexto.rule_lists():
        motivo = _command_denied_by_rules(
            analisis, replace(contexto, reglas=reglas), cwd
        )
        if motivo is not None:
            return Decision(Accion.DENEGAR, riesgo, motivo)
    frontera = _frontera_del_guion(guion, contexto, cwd)
    # A server is something the user declares: one the model added would get the
    # network and the tools that nobody chose.
    if _runs_of_this_product(guion, "mcp", _MCP_CHANGES):
        return Decision(
            Accion.DENEGAR,
            riesgo,
            "the user's MCP servers are changed by the user only (`mag mcp`)",
        )
    if _runs_of_this_product(guion, "service", _SERVICE_STARTS):
        return Decision(
            Accion.DENEGAR,
            riesgo,
            "the service is started by the user only (`mag service`): it prints "
            "the user's credentials",
        )
    credencial = _runs_credential_verb(guion)
    if credencial is not None:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"`mag {' '.join(credencial)}` hands out credentials: "
            "only the user runs it",
        )

    if _diff_opaco(guion, contexto):
        return Decision(
            Accion.CONFIRMAR,
            riesgo,
            "no se sabe qué ficheros toca el diff (`patch` sin fichero o `git apply`) "
            "y hay reglas edit deny: se pide confirmar en todos los modos",
        )

    if sonda:
        return Decision(
            Accion.PERMITIR, riesgo, "sonda de solo lectura de la propia interfaz"
        )
    if contexto.pre_tool != "allow":
        return Decision(Accion.CONFIRMAR, riesgo, "el hook pre_tool está en ask")

    # In `automatico` a command that is not dangerous asks only for a rule
    # somebody wrote.
    automatico = contexto.permiso == PermissionMode.AUTOMATICO
    calm = automatico and riesgo != SecurityRisk.HIGH
    if automatico:
        escrita = _written_ask_of_command(analisis, contexto, cwd)
        if escrita is not None:
            return Decision(Accion.CONFIRMAR, riesgo, escrita)
    if automatico and riesgo != SecurityRisk.HIGH:
        missing = _missing(
            contexto, _grants_of_command(guion, contexto, shell_dir or cwd, cwd)
        )
        if missing:
            return _asks_for(missing, riesgo)
    if not calm and frontera is not None and frontera[0] == "ask":
        # Fuera del proyecto sin regla que lo permita: se pregunta aunque el
        # modo no pidiera nada. El defecto de la familia es preguntar.
        return Decision(Accion.CONFIRMAR, riesgo, frontera[1])

    lectura = None if calm else _read_to_confirm(guion, contexto, cwd)
    if lectura is not None:
        return Decision(Accion.CONFIRMAR, riesgo, lectura)

    if not politica_de_permiso(contexto.permiso).should_confirm(riesgo):
        if _programa_opaco(guion, contexto):
            return Decision(
                Accion.CONFIRMAR,
                riesgo,
                f"modo {contexto.permiso}: hay reglas bash deny y no se sabe qué "
                "programa lanza el guion (solo se conoce al ejecutar), así que "
                "ninguna puede negarlo",
            )
        return Decision(
            Accion.PERMITIR, riesgo, f"modo {contexto.permiso}: riesgo {riesgo}"
        )
    peligro = _riesgo_de_git(guion)
    if (
        riesgo != SecurityRisk.HIGH
        and analisis.simple is not None
        and not analisis.incierto
        and not _lectura_incierta(guion, contexto, cwd)
        and not _escritura_incierta(guion, contexto, cwd)
    ):
        permitida = regla_ganadora(contexto.reglas, _HERRAMIENTA_SHELL, analisis.simple)
        if permitida is not None and permitida.veredicto == "allow":
            if peligro is None:
                return Decision(
                    Accion.PERMITIR,
                    riesgo,
                    f"la regla de permisos «bash {permitida.patron}» lo permite",
                )
            return Decision(
                Accion.CONFIRMAR,
                riesgo,
                f"la regla «bash {permitida.patron}» no dispensa esto: {peligro}",
            )
    motivo = f"modo {contexto.permiso}: riesgo {riesgo}"
    if peligro is not None:
        motivo += f"; {peligro}"
    return Decision(Accion.CONFIRMAR, riesgo, motivo)


#: Programs whose words are text, not files they open.
_ONLY_PRINT = frozenset({"echo", "printf", "write-host", "write-output"})
#: What separates the file names inside one word of a command.
_PIECES = re.compile(r"""[\s'"`()\[\]{}=,;|<>@]+""")


#: What makes an unquoted word a pattern that the shell expands into names.
_WILDCARD = re.compile(r"[*?\[]")
#: A command that makes a link or a junction.
_MAKES_LINKS = re.compile(
    r"(?<![\w.-])(?:ln|mklink|junction|createjunction|\w*symlink\w*|symboliclink"
    r"|hardlink\w*|cp\s+(?:[^\s;|&]+\s+)*?(?:-[a-z]*[sl][a-z]*|--symbolic-link"
    r"|--link))(?![\w-])",
    re.IGNORECASE,
)


def _secret_words(
    guion: Analisis, wanted: Callable[[str], bool] = is_secret_file
) -> Iterator[tuple[str, bool]]:
    """The words of a script that name a secret file, quoted code included, and
    the patterns that may expand to one, flagged as such."""
    words: list[Palabra] = [*guion.lecturas, *guion.escrituras]
    for invocacion in guion.invocaciones:
        programa = (invocacion.programa or "").lower()
        if programa in _ONLY_PRINT:
            continue
        palabras = invocacion.palabras
        if programa in _VERBOS_CON_PATRON:
            palabras = _operandos_de_lectura(invocacion)
        words.extend(palabras)
    for word in words:
        for form in word.formas:
            for piece in _PIECES.split(form):
                # `HEAD:.env` names the file of a revision; `C:` is a drive.
                before, colon, after = piece.partition(":")
                if colon and len(before) > 1:
                    piece = after
                if wanted(piece):
                    yield piece, False
            if not word.literal and _WILDCARD.search(form):
                yield form, True


def _whole_words(guion: Analisis) -> tuple[str, ...]:
    """The words of a script as they are, unsplit: a name may hold a space."""
    words = [*guion.lecturas, *guion.escrituras]
    for one in guion.invocaciones:
        if one.programa not in _ONLY_PRINT:
            words.extend(one.palabras)
    return tuple(dict.fromkeys(form for word in words for form in word.formas))


def _secret_files_of(
    guion: Analisis, contexto: ContextoDePuerta, directory: str | None
) -> Iterator[str]:
    """The secret files a script run in `directory` names or reaches."""

    def judged(word: str, written: bool) -> Iterator[str]:
        reached = formas_resueltas(word, contexto.variables, directory)
        followed = [path for path in reached if is_secret_file(path)]
        if followed:
            yield from followed
        elif written and is_secret_file(word):
            yield forma_canonica(word, contexto.variables, directory)

    for word, pattern in _secret_words(guion, bool):
        if not pattern:
            yield from judged(word, True)
        # As the shell does, `*` does not reach a name that starts with a dot.
        elif directory:
            path = forma_canonica(word, contexto.variables, directory)
            for match in sorted(glob.glob(os.path.join(directory, path))):
                yield from judged(match, True)
    for word in _whole_words(guion):
        yield from judged(word, False)


def _real(path: str) -> str:
    return os.path.realpath(path).replace("\\", "/")


def _protected(path: str, contexto: ContextoDePuerta, project: str | None) -> bool:
    """Whether a canonical path is a protected file inside the project."""
    if not project:
        return is_protected_file(path)
    root = forma_canonica(project, contexto.variables, None)
    # A UNC path is not looked up: that reaches the network.
    for name in (path,) if path.startswith("//") else (path, _real(path)):
        for base in (root, _real(root)):
            prefix = base.rstrip("/") + "/"
            if name.casefold().startswith(prefix.casefold()) and is_protected_file(
                name[len(prefix) :]
            ):
                return True
    return False


def _holds_protected(
    word: str, path: str, contexto: ContextoDePuerta, project: str | None
) -> bool:
    """Whether a link to `path` would reach a protected file."""
    if leads_to_protected(word):
        return True
    if not project:
        return False
    root = forma_canonica(project, contexto.variables, None).rstrip("/")
    return f"{root}/".casefold().startswith(path.rstrip("/").casefold() + "/")


def _folder_of(path: str) -> str:
    return path if os.path.isdir(path) else path.rsplit("/", 1)[0]


def _outside_folders(
    form: str, contexto: ContextoDePuerta, directory: str | None, project: str
) -> Iterator[str]:
    """Each folder outside the project that writing `form` would reach and that
    no rule allows: the text and what a link leads to."""
    canonical, outside = forma_fuera(form, contexto.variables, directory, project)
    followed = [
        path
        for path in formas_resueltas(form, contexto.variables, directory)
        if fuera_del_proyecto(_real(path), _real(project))
    ]
    # A resolved path is literal: only the text may still hold an expansion.
    textual = [canonical] if outside and not es_incierta(canonical) else []
    for path in (*followed, *textual):
        if (
            path.casefold() not in _DISPOSITIVOS
            and veredicto_externo(contexto.reglas, path, contexto.variables) != "allow"
        ):
            yield _folder_of(path)


def _grants_of_command(
    guion: Analisis, contexto: ContextoDePuerta, cwd: str | None, project: str | None
) -> tuple[Grant, ...]:
    """What a command run in `cwd` needs a permission for in `automatico`."""
    directories = _directorios(guion, contexto, cwd)
    needed = [
        Grant(SECRET, path)
        for path in _secret_files_of(guion, contexto, directories[-1])
    ]
    links = _MAKES_LINKS.search(" ".join(one.original for one in guion.invocaciones))
    pieces = [word for word, _ in _secret_words(guion, bool)]
    wholes = _whole_words(guion)
    # A copy writes to the folder joined with the name of each source.
    copied = dict.fromkeys(
        form
        for invocacion in guion.invocaciones
        for word in destinos_de_copia(invocacion)
        for form in word.formas
    )
    for word in dict.fromkeys((*pieces, *wholes, *copied)):
        reached = formas_resueltas(word, contexto.variables, directories[-1])
        followed = [path for path in reached if _protected(path, contexto, project)]
        needed += [Grant(PROTECTED, path) for path in followed]
        if followed or not (word in pieces or word in copied):
            continue
        path = forma_canonica(word, contexto.variables, directories[-1])
        if (
            _protected(path, contexto, project)
            or (links and _holds_protected(word, path, contexto, project))
            or (word in copied and leads_to_protected(word))
        ):
            needed.append(Grant(PROTECTED, path))
    if project:
        written = [
            (form, directory)
            for directory in directories
            for word in _palabras_de_escritura(guion)
            for form in word.formas
        ]
        # What a link leads to is writable through it: its operands count too.
        if links:
            written += [
                (word, directories[-1])
                for word in wholes
                # `-s` and `/J` are switches, not paths.
                if not (word.startswith("-") or (len(word) == 2 and word[0] == "/"))
            ]
        for form, directory in written:
            needed += [
                Grant(FOLDER, folder)
                for folder in _outside_folders(form, contexto, directory, project)
            ]
    return tuple(dict.fromkeys(needed))


def _grants_of_resource(
    recurso: tuple[str, str] | None,
    contexto: ContextoDePuerta,
    cwd: str | None,
    plan_file: str | None,
) -> tuple[Grant, ...]:
    """The same for the path a tool reads or edits."""
    if recurso is None or recurso[0] not in _HERRAMIENTAS_DE_RUTA:
        return ()
    written = formas_canonicas(recurso[1], contexto.variables, cwd, literal=True)
    reached = formas_resueltas(recurso[1], contexto.variables, cwd, literal=True)

    def named(matches: Callable[[str], bool]) -> Sequence[str]:
        """What a link leads to if that matches, else the path as written."""
        followed = [path for path in reached if matches(path)]
        return followed or [path for path in written if matches(path)]

    needed = [Grant(SECRET, path) for path in named(is_secret_file)]
    if recurso[0] == "edit" and plan_file is None:
        needed += [
            Grant(PROTECTED, path)
            for path in named(lambda path: _protected(path, contexto, cwd))
        ]
        if cwd:
            outer = [
                path for path in reached if fuera_del_proyecto(_real(path), _real(cwd))
            ]
            outer += [path for path in written if fuera_del_proyecto(path, cwd)]
            needed += [
                Grant(FOLDER, _folder_of(path))
                for path in outer
                if veredicto_externo(contexto.reglas, path, contexto.variables)
                != "allow"
            ]
    return tuple(dict.fromkeys(needed))


def _granted(contexto: ContextoDePuerta, asked: Grant) -> bool:
    homes = tuple(value for name, value in contexto.variables if name == "HOME")
    return any(grant.covers(asked, homes) for grant in contexto.granted)


def _missing(
    contexto: ContextoDePuerta, needed: tuple[Grant, ...]
) -> tuple[Grant, ...]:
    return tuple(grant for grant in needed if not _granted(contexto, grant))


def _asks_for(missing: tuple[Grant, ...], riesgo: SecurityRisk) -> Decision:
    asked = "; ".join(grant.described() for grant in missing)
    return Decision(Accion.CONFIRMAR, riesgo, f"asks first: {asked}", missing)


def ask_for_work_dir(
    comando: str, contexto: ContextoDePuerta, work_dir: str, cwd: str | None
) -> Decision | None:
    """The question a command raises by running in another directory, or None."""
    resolved, _ = directorio_de_trabajo(work_dir, contexto, cwd)
    if resolved is None or contexto.permiso != PermissionMode.AUTOMATICO:
        return None
    guion = analizar_guion(comando)
    missing = _missing(contexto, _grants_of_command(guion, contexto, resolved, cwd))
    return _asks_for(missing, SecurityRisk.UNKNOWN) if missing else None


def ask_for_project_command(
    decision: Decision, contexto: ContextoDePuerta, grant: Grant
) -> Decision:
    """In `automatico`, what the project brings asks until the user said always.

    A dangerous one keeps asking every time and offers no always.
    """
    if (
        contexto.permiso != PermissionMode.AUTOMATICO
        or decision.accion is Accion.DENEGAR
        or _granted(contexto, grant)
    ):
        return decision
    if decision.accion is Accion.PERMITIR:
        return _asks_for((grant,), decision.riesgo)
    if decision.grants:
        return _asks_for((*decision.grants, grant), decision.riesgo)
    return decision


def only_dangerous(contexto: ContextoDePuerta) -> ContextoDePuerta:
    """The context of a tool of the default set, in every one of its readings."""
    return replace(
        contexto,
        only_dangerous_asks=True,
        topes=tuple(only_dangerous(tope) for tope in contexto.topes),
    )


def _written_ask(
    recurso: tuple[str, str] | None, contexto: ContextoDePuerta, cwd: str | None
) -> str | None:
    """Why an `ask` rule somebody wrote governs this resource, or None."""
    if recurso is None:
        return None
    herramienta, entrada = recurso
    for reglas in contexto.written_rules:
        if herramienta in _HERRAMIENTAS_DE_RUTA:
            regla = regla_de_ruta(herramienta, entrada, reglas, contexto.variables, cwd)
            if any(
                r.herramienta == "external_directory" and r.veredicto == "ask"
                for r in reglas
            ):
                fuera = _frontera_de_herramienta(
                    recurso, replace(contexto, reglas=reglas), cwd
                )
                if fuera is not None:
                    return fuera[1]
        else:
            regla = regla_ganadora(reglas, herramienta, entrada)
        if regla is not None and regla.veredicto == "ask":
            return f"a written rule asks first ({regla.herramienta} {regla.patron})"
    return None


def _written_ask_of_command(
    analisis: "_Analisis", contexto: ContextoDePuerta, cwd: str | None
) -> str | None:
    """The same for a command: its written `ask` rules, read as the denials are."""
    for reglas in contexto.written_rules:
        if not any(regla.veredicto == "ask" for regla in reglas):
            continue
        como_deny = tuple(
            replace(regla, veredicto="deny") if regla.veredicto == "ask" else regla
            for regla in reglas
        )
        denied = _command_denied_by_rules(
            analisis, replace(contexto, reglas=como_deny), cwd
        )
        if denied is not None:
            return "a written rule asks first"
    return None


def _declared_denial(
    recurso: tuple[str, str], contexto: ContextoDePuerta, cwd: str | None
) -> str | None:
    """Why a list declared in a file denies this resource, or None.

    A path is compared in every form it has, as the operands of a command are:
    `edit prod/*` holds for the absolute path the file editor uses.
    """
    herramienta, entrada = recurso
    for reglas in contexto.declared_lists:
        frontera = _frontera_de_herramienta(
            recurso, replace(contexto, reglas=reglas), cwd
        )
        if frontera is not None and frontera[0] == "deny":
            return frontera[1]
        if herramienta in _HERRAMIENTAS_DE_RUTA:
            hallada = regla_que_deniega(
                herramienta, entrada, reglas, contexto.variables, cwd
            )
            regla = None if hallada is None else hallada[1]
        else:
            regla = regla_ganadora(reglas, herramienta, entrada)
        if regla is not None and regla.veredicto == "deny":
            return (
                f"una regla de permisos deniega «{entrada}» "
                f"({herramienta} {regla.patron})"
            )
    return None


def is_plan_file(ruta: str, directorio: str) -> bool:
    """Whether an absolute path is strictly inside the plan directory.

    Only a Windows path is compared without case: elsewhere `PLAN` is a sibling.
    """
    ruta, raiz = ruta.replace("\\", "/"), directorio.rstrip("/") + "/"
    if raiz[1:3] == ":/":
        ruta, raiz = ruta.casefold(), raiz.casefold()
    return ruta.startswith(raiz) and len(ruta) > len(raiz)


def _edits_the_plan(
    recurso: tuple[str, str] | None, contexto: ContextoDePuerta, cwd: str | None
) -> str | None:
    """The canonical path of a plan file an action edits, or None."""
    if not recurso or recurso[0] != "edit" or contexto.plan_directory is None:
        return None
    canonica = forma_canonica(recurso[1], contexto.variables, cwd)
    if es_incierta(canonica) or not is_plan_file(canonica, contexto.plan_directory):
        return None
    return canonica


def _rule_of_the_plan_file(
    canonica: str, contexto: ContextoDePuerta, cwd: str | None
) -> Regla | None:
    """The rule that decides a plan file: the last for its path, or a denial.

    The path is compared as the profile's rules write it, absolute and with `/`.
    A rule of the user may name it from the project, and its `deny` counts too;
    the one that is not counted there is the profile's own `edit *`, which the
    absolute path has already answered.
    """
    regla = regla_ganadora(contexto.reglas, "edit", canonica)
    if regla is not None and regla.veredicto == "deny":
        return regla
    for forma in formas_para_reglas(canonica, contexto.variables, cwd):
        otra = regla_ganadora(contexto.reglas, "edit", forma)
        if otra is None or otra.veredicto != "deny" or otra == EDIT_NOTHING:
            continue
        return otra
    return regla


def _plan_refusal(contexto: ContextoDePuerta) -> str:
    """Why the `plan` execution runs nothing that is not a read."""
    motivo = "modo plan: propone, no ejecuta (solo se permite lo de lectura)"
    if contexto.plan_directory is None:
        return motivo
    return f"{motivo}; the plan files go in {contexto.plan_directory}"


def readable_unasked(
    ruta: str, contexto: ContextoDePuerta, cwd: str | None, searched: str
) -> bool:
    """Whether the agent would read this file without being asked, in this context.

    It is for what a search shows of files nobody named. What the permission mode
    would ask of every read does not count —the search itself was decided—; a
    `deny` or `ask` rule about the file, a protected path and the external
    boundary do. A searched folder outside the project was approved by the call
    that named it, so it is the boundary for its files. In `bypass` what an `ask`
    rule covers is read, as everywhere.
    """

    def without_mode(uno: ContextoDePuerta) -> ContextoDePuerta:
        return replace(
            uno,
            permiso=PermissionMode.BYPASS
            if uno.permiso == PermissionMode.BYPASS
            else PermissionMode.AUTOMATICO,
            pre_tool="deny" if uno.pre_tool == "deny" else "allow",
            topes=tuple(without_mode(tope) for tope in uno.topes),
        )

    def decided(base: str | None) -> Accion:
        return decidir_herramienta(
            solo_lectura=True,
            riesgo=SecurityRisk.LOW,
            contexto=without_mode(contexto),
            recurso=("read", ruta),
            cwd=base,
        ).accion

    if decided(cwd) is Accion.DENEGAR:
        return False
    outside = fuera_del_proyecto(searched, cwd)
    if decided(searched if outside else cwd) is not Accion.PERMITIR:
        return False
    if contexto.permiso == PermissionMode.BYPASS:
        return True
    for reglas in contexto.rule_lists():
        regla = regla_de_ruta("read", ruta, reglas, contexto.variables, cwd)
        if regla is None or regla.veredicto != "ask":
            continue
        # The built-in rule on env files is the one an "always" answers.
        secrets = _grants_of_resource(("read", ruta), contexto, cwd, None)
        if regla not in contexto.confirming_rules or _missing(contexto, secrets):
            return False
    return True


def refused_by_name(nombre: str, contexto: ContextoDePuerta) -> Decision | None:
    """The denial of a tool by its name alone, or None.

    It is for an action that carries no resource, or whose resource is not the
    tool itself: a `deny` rule for the name —or for every tool, `*`— would have
    nothing to match otherwise.
    """
    for reglas in contexto.rule_lists():
        regla = regla_ganadora(reglas, nombre, "")
        if regla is not None and regla.veredicto == "deny":
            return Decision(
                Accion.DENEGAR,
                SecurityRisk.UNKNOWN,
                f"a permission rule denies the tool «{nombre}» "
                f"({regla.herramienta} {regla.patron})",
            )
    return None


def decidir_herramienta(
    *,
    solo_lectura: bool,
    riesgo: SecurityRisk,
    contexto: ContextoDePuerta,
    recurso: tuple[str, str] | None = None,
    cwd: str | None = None,
) -> Decision:
    """Qué hacer con una acción del agente que no es un comando de shell.

    Args:
        solo_lectura: La herramienta declara que no modifica nada.
        riesgo: El riesgo que declaró la acción (UNKNOWN si nadie lo evaluó).
        contexto: La configuración vigente.
        recurso: `(tool, input)` with the name the permission rules use (`read`
            or `edit`) and the path the action acts on, for the tools that have
            one (the file editor); or the MCP identity of the tool
            —`mcp:<server>:<tool>`, the name the owner decided on (P-042), which
            `domain.risk.mcp.nombre_mcp` builds— and its arguments, for the tools
            of an MCP server. In both cases a `deny` rule denies it in every
            mode; an `allow` one dispenses the confirmation unless the risk is
            HIGH, as with commands. A protected path of the context is always
            denied, whatever the rule says (and so are arguments naming it).
        cwd: El directorio de trabajo, para las rutas relativas.
    """

    def con(uno: ContextoDePuerta) -> Decision:
        return decidir_herramienta(
            solo_lectura=solo_lectura,
            riesgo=riesgo,
            contexto=uno,
            recurso=recurso,
            cwd=cwd,
        )

    if contexto.topes:
        return _sin_aflojar(contexto, con)
    if contexto.reglas_del_sistema is not None:
        return _con_el_sistema(contexto, con)
    negativa = _negativa_de_agente(contexto, riesgo)
    if negativa is not None:
        return negativa
    if contexto.pre_tool == "deny":
        return Decision(Accion.DENEGAR, riesgo, "el hook pre_tool está en deny")
    plan_file = _edits_the_plan(recurso, contexto, cwd)
    exenta = plan_file is not None or (
        recurso is not None and recurso[0] in contexto.plan_exempt
    )
    if contexto.agente == AgentMode.PLAN and not solo_lectura and not exenta:
        return Decision(Accion.DENEGAR, riesgo, _plan_refusal(contexto))
    de_ruta = recurso is not None and recurso[0] in _HERRAMIENTAS_DE_RUTA
    protegida = (
        ruta_protegida_tocada(
            recurso[1],
            contexto.rutas_protegidas,
            contexto.variables,
            cwd,
            literal=de_ruta,
        )
        if recurso
        else None
    )
    if recurso and protegida is not None:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"«{recurso[1]}» es una ruta protegida ({protegida}): "
            "ninguna herramienta la toca",
        )
    if (
        recurso
        and recurso[0] == "edit"
        and any(
            map(
                dispositivo_de_windows,
                formas_canonicas(recurso[1], contexto.variables, cwd, literal=True),
            )
        )
    ):
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"«{recurso[1]}» nombra un dispositivo de Windows, no un fichero",
        )
    declarada = _declared_denial(recurso, contexto, cwd) if recurso else None
    if declarada is not None:
        return Decision(Accion.DENEGAR, riesgo, declarada)
    frontera = _frontera_de_herramienta(recurso, contexto, cwd)
    if frontera is not None and frontera[0] == "deny":
        return Decision(Accion.DENEGAR, riesgo, frontera[1])
    if plan_file is not None:
        regla = _rule_of_the_plan_file(plan_file, contexto, cwd)
    elif recurso and de_ruta:
        regla = regla_de_ruta(*recurso, contexto.reglas, contexto.variables, cwd)
    else:
        regla = regla_ganadora(contexto.reglas, *recurso) if recurso else None
    if regla is not None and regla.veredicto == "deny" and recurso:
        return Decision(
            Accion.DENEGAR,
            riesgo,
            f"una regla de permisos deniega «{recurso[1]}» ({recurso[0]} {regla.patron})",
        )
    if contexto.pre_tool != "allow":
        return Decision(Accion.CONFIRMAR, riesgo, "el hook pre_tool está en ask")

    answered = False
    if contexto.permiso == PermissionMode.AUTOMATICO:
        escrita = _written_ask(recurso, contexto, cwd)
        if escrita is not None:
            return Decision(Accion.CONFIRMAR, riesgo, escrita)
        needed = _grants_of_resource(recurso, contexto, cwd, plan_file)
        missing = _missing(contexto, needed)
        if missing and (contexto.only_dangerous_asks or riesgo != SecurityRisk.HIGH):
            return _asks_for(missing, riesgo)
        answered = bool(needed) and not missing

    if contexto.only_dangerous_asks and contexto.permiso == PermissionMode.AUTOMATICO:
        return Decision(
            Accion.PERMITIR,
            riesgo,
            f"modo automatico: riesgo {riesgo}; only dangerous commands are asked",
        )

    if frontera is not None and frontera[0] == "ask" and not answered:
        # Fuera del proyecto sin regla que lo permita: se pregunta aunque el
        # modo no pidiera nada. El defecto de la familia es preguntar.
        return Decision(Accion.CONFIRMAR, riesgo, frontera[1])

    if (
        recurso
        and recurso[0] == "read"
        and contexto.permiso != PermissionMode.BYPASS
        and not answered
    ):
        lectura = _confirmed_read(recurso[1], contexto, cwd, cwd)
        if lectura is not None:
            return Decision(Accion.CONFIRMAR, riesgo, lectura)

    efectivo = SecurityRisk.LOW if solo_lectura else riesgo
    if not politica_de_permiso(contexto.permiso).should_confirm(efectivo):
        return Decision(
            Accion.PERMITIR, efectivo, f"modo {contexto.permiso}: riesgo {efectivo}"
        )
    if (
        regla is not None
        and regla.veredicto == "allow"
        and recurso
        and efectivo != SecurityRisk.HIGH
    ):
        return Decision(
            Accion.PERMITIR,
            efectivo,
            f"la regla de permisos «{recurso[0]} {regla.patron}» lo permite",
        )
    return Decision(
        Accion.CONFIRMAR, efectivo, f"modo {contexto.permiso}: riesgo {efectivo}"
    )


def decidir_entrada(contexto: ContextoDePuerta) -> Decision:
    """Qué hacer con una tecla enviada a un proceso que ya corre (`C-c`, `ENTER`…).

    No es un comando: no lanza nada nuevo, el proceso ya pasó por la puerta al
    arrancar. Solo el hook `pre_tool` la alcanza, como a cualquier herramienta.
    """
    negativa = _negativa_de_agente(contexto, SecurityRisk.LOW)
    if negativa is not None:
        return negativa
    if contexto.pre_tool == "deny":
        return Decision(
            Accion.DENEGAR, SecurityRisk.LOW, "el hook pre_tool está en deny"
        )
    if contexto.pre_tool != "allow":
        return Decision(
            Accion.CONFIRMAR, SecurityRisk.LOW, "el hook pre_tool está en ask"
        )
    return Decision(
        Accion.PERMITIR,
        SecurityRisk.LOW,
        "tecla a un proceso que ya corre: no es un comando",
    )


_ORDEN = {Accion.PERMITIR: 0, Accion.CONFIRMAR: 1, Accion.DENEGAR: 2}


def decidir_recursos(
    *,
    solo_lectura: bool,
    riesgo: SecurityRisk,
    contexto: ContextoDePuerta,
    recursos: tuple[tuple[str, str], ...] = (),
    cwd: str | None = None,
) -> Decision:
    """La decisión más estricta sobre todas las rutas de una acción.

    Un parche o una búsqueda nombran varias rutas (`(herramienta, ruta)`, como en
    `decidir_herramienta`): basta que una sea denegada para denegar la acción, y
    solo se dispensa si se dispensan todas. Sin rutas, es `decidir_herramienta`.
    """
    decisiones = [
        decidir_herramienta(
            solo_lectura=solo_lectura,
            riesgo=riesgo,
            contexto=contexto,
            recurso=recurso,
            cwd=cwd,
        )
        for recurso in recursos
    ] or [
        decidir_herramienta(solo_lectura=solo_lectura, riesgo=riesgo, contexto=contexto)
    ]
    estricta = max(decisiones, key=lambda decision: _ORDEN[decision.accion])
    if estricta.accion is not Accion.CONFIRMAR:
        return estricta
    asked = [one for one in decisiones if one.accion is Accion.CONFIRMAR]
    if not all(one.grants for one in asked):
        return replace(estricta, grants=())
    grants = dict.fromkeys(grant for one in asked for grant in one.grants)
    return replace(estricta, grants=tuple(grants))


# --- The four parameters of the shell tool (B-27) ---------------------------

#: How much a single command may ask for, in milliseconds: an hour. Anything
#: longer is a background job, which does not hold the turn.
TOPE_DE_TIMEOUT_MS = 3_600_000


@dataclass(frozen=True, slots=True)
class ParametrosDeShell:
    """The four parameters the shell tool accepts besides the command (B-27).

    They are the plain values as they arrive in the action: nothing is read from
    the disk and nothing is executed here, so the decision stays a pure function.
    """

    work_dir: str | None = None
    timeout_ms: int | None = None
    background: bool = False
    output_file: str | None = None


def directorio_de_trabajo(
    texto: str | None, contexto: ContextoDePuerta, cwd: str | None
) -> tuple[str | None, str]:
    """The working directory of a command, resolved, or why it cannot be decided.

    A directory that only settles when the shell expands it (`$DIR`, `~/…` with
    nothing to expand, `proy*`) is not decided: the gate would be deciding a path
    it does not see, and the command runs somewhere nobody authorised. A relative
    one is absolute from the `cwd` of the conversation, as any other path the
    gate compares.
    """

    if texto is None or not texto.strip():
        return None, ""
    forma = texto.strip()
    if es_incierta(forma):
        return None, (
            f"«{texto}» no es un directorio que se pueda decidir: lleva algo que "
            "solo se sabe al ejecutar"
        )
    canonica = forma_canonica(forma, contexto.variables, cwd)
    if not canonica or canonica in {".", "/"} or es_incierta(canonica):
        return None, (f"«{texto}» no resuelve a un directorio: no se ejecuta en él")
    return canonica, ""


def decidir_shell(
    comando: str,
    parametros: ParametrosDeShell,
    contexto: ContextoDePuerta,
    cwd: str | None = None,
) -> Decision:
    """What the four parameters ADD to the decision the gate has already made.

    The gate decides every action before executing it —the command included, and
    the confirmation it asks for is answered in the tray—, so this is not a second
    decision of the command: it is the decision of what the parameters bring that
    the command alone did not name. Two things, both only when a `work_dir` is
    given:

    - the command, decided from that directory: what a relative path names
      depends on where it runs, so a directory can deny what the same command,
      without it, had allowed. A refusal of the command is a refusal: it stands.
      Its confirmation is NOT asked again —asking twice would refuse, once
      accepted, the command the owner just approved;
    - the directory itself, as the path it is: the `read` rules and the protected
      paths of the context, the same rule that already governs any other path
      outside the working directory. This one nobody else has named, so what it
      asks for is asked (and a tool, which cannot ask, refuses with the reason).

    `background` adds nothing of its own: a command that runs in the background
    is judged by the same rules as one that holds the turn, because the same
    command runs either way. `timeout_ms` and `output_file` neither: they bound
    a run and say where its output lands, they do not change what runs. With no
    working directory there is nothing to add at all.
    """

    riesgo = classify_command(comando)
    if not parametros.work_dir or not parametros.work_dir.strip():
        return Decision(
            Accion.PERMITIR,
            riesgo,
            "los parámetros no añaden ninguna ruta que decidir",
        )
    resuelta, motivo = directorio_de_trabajo(parametros.work_dir, contexto, cwd)
    if motivo or resuelta is None:
        return Decision(Accion.DENEGAR, riesgo, motivo)
    directorio = resuelta
    del_comando = decidir_comando(comando, contexto, directorio)
    if del_comando.accion is Accion.DENEGAR:
        return del_comando
    # The directory is decided as a read, not as the command: it is the command
    # that decides whether anything runs, and `decidir_comando` has already
    # spoken for it. Deciding the directory as a write would refuse a `ls` with
    # a directory in the `plan` mode, where reading is allowed.
    del_directorio = decidir_recursos(
        solo_lectura=True,
        riesgo=riesgo,
        contexto=only_dangerous(contexto),
        recursos=(("read", directorio),),
        cwd=directorio,
    )
    if del_directorio.accion is Accion.CONFIRMAR:
        return Decision(
            Accion.CONFIRMAR,
            riesgo,
            f"{del_directorio.motivo} (el directorio «{directorio}»)",
        )
    return del_directorio
