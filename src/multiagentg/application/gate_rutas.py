"""Las rutas que vigila la puerta de ejecución, nombradas como las nombra el shell.

`permisos.toml` habla de rutas (`read *.env`) y el agente las escribe como quiere:
`./.env`, `~/.multiagentg/.env`, `"$HOME/.multiagentg/.env"`, `--file=.env`,
`@.env` (la forma de `curl`). Aquí cada operando se lleva a una forma comparable,
sin tocar el disco: no se resuelven enlaces simbólicos ni se sabe qué ficheros
hay. Sirve a dos comprobaciones de la puerta:

- las rutas protegidas del contexto (por ejemplo el `.env` del estado, que lleva
  el token, o `/proc/*/environ`), que ningún comando puede nombrar, en ningún
  modo. Una ruta protegida puede llevar `*` (vale por cualquier tramo); y un
  comodín o unas llaves del shell que pueden expandirse a ella
  (`~/.multiagentg/.e*`, `.en{v,x}`) cuentan como nombrarla, con la regla del
  shell de que `*` y `?` no casan con un punto inicial (salvo en Windows);
- las reglas `read` y `edit` de `permisos.toml`, aplicadas a los ficheros que un
  comando abre (`read`) o escribe, crea, mueve y borra (`edit`).

Sin efectos: las variables de entorno llegan ya leídas.
"""

import posixpath
import re
from collections.abc import Iterator
from fnmatch import fnmatchcase

from multiagentg.domain.risk.reglas import Regla, regla_ganadora

__all__ = [
    "RUTAS_DE_PROCESO",
    "Variables",
    "es_incierta",
    "forma_canonica",
    "formas_para_reglas",
    "governing_rule_among",
    "regla_que_deniega",
    "ruta_protegida_tocada",
]

#: `(NOMBRE, valor)` de las variables que se expanden al nombrar una ruta.
Variables = tuple[tuple[str, str], ...]

#: Lo que en Linux delata al servidor: su entorno (que tras P-075 ya no lleva el
#: token de sesión, pero sí la clave de los secretos y las de los proveedores), su
#: línea de órdenes (donde el token tampoco viaja: su flag se retiró, P-092) y su
#: memoria, y la raíz y el directorio de otro proceso, que dan el `.env` del
#: estado por otro camino. El `*` vale por el pid, `self` y `task/<tid>`. Se
#: protegen igual que el `.env` del estado (P-075).
RUTAS_DE_PROCESO: tuple[str, ...] = (
    "/proc/*/environ",
    "/proc/*/cmdline",
    "/proc/*/mem",
    "/proc/*/root",
    "/proc/*/cwd",
)

_VARIABLE = re.compile(r"\$\{(\w+)\}|\$env:(\w+)|\$(\w+)|%(\w+)%", re.IGNORECASE)
_UNIDAD = re.compile(r"[A-Za-z]:/")
_INCIERTA = re.compile(r"[$*?\[`{]")
_TILDE = re.compile(r"(?<![\w~])~(?=[/\\])")
_LLAVES = re.compile(r"\{([^{}]*,[^{}]*)\}")
#: Cuántas formas como máximo saca de unas llaves: `{a,b}{c,d}` son cuatro.
_TOPE_DE_LLAVES = 64
#: Con qué se sustituye el `*` de una ruta protegida para compararla con un comodín.
_MUESTRAS = ("self", "1")


def es_incierta(ruta: str) -> bool:
    """True si la ruta lleva algo que solo se sabe al expandir (`$x`, comodines)."""
    return bool(_INCIERTA.search(ruta))


def _expandir(texto: str, variables: dict[str, str]) -> str:
    def sustituir(coincidencia: re.Match[str]) -> str:
        nombre = next(grupo for grupo in coincidencia.groups() if grupo)
        return variables.get(nombre.upper(), coincidencia.group(0))

    texto = _VARIABLE.sub(sustituir, texto)
    if texto == "~" or texto.startswith(("~/", "~\\")):
        hogar = variables.get("HOME")
        if hogar:
            texto = hogar + texto[1:]
    return texto


def forma_canonica(texto: str, variables: Variables, cwd: str | None) -> str:
    """La ruta con variables y `~` expandidos, absoluta respecto a `cwd` y normalizada.

    Las barras invertidas se leen como separadores (rutas de Windows). Una ruta
    que todavía lleva expansiones sin resolver se devuelve tal cual.
    """
    tabla = {nombre.upper(): valor for nombre, valor in variables}
    ruta = _expandir(texto, tabla).replace("\\", "/")
    if not ruta or es_incierta(ruta):
        return ruta
    if cwd and not (ruta.startswith("/") or _UNIDAD.match(ruta)):
        ruta = posixpath.join(cwd.replace("\\", "/"), ruta)
    return posixpath.normpath(ruta)


def _nombrada_en(texto: str, objetivo: str, variables: Variables) -> bool:
    """True si `texto` lleva escrita entera la ruta `objetivo` (canónica y en minúsculas).

    Es lo que ve la puerta de un programa que lee el fichero por dentro:
    `python -c "open('/ruta/.env')"`, `awk 'BEGIN{getline < "/ruta/.env"}'`. Solo
    vale para la ruta completa tal como se escribió (con `~` o variables
    conocidas): una que el programa arma al ejecutar no se ve.
    """
    tabla = {nombre.upper(): valor for nombre, valor in variables}
    plano = _expandir(texto, tabla)
    hogar = tabla.get("HOME")
    if hogar:
        plano = _TILDE.sub(lambda _: hogar, plano)
    plano = plano.replace("\\", "/").casefold()
    return _buscado(objetivo).search(plano) is not None


def _buscado(objetivo: str) -> re.Pattern[str]:
    """Cómo se busca la ruta escrita entera dentro de un texto.

    Un patrón (con `*`) solo cuenta si empieza donde empieza una ruta: sin una letra
    o un punto delante, `/home/yo/proc/self/environ` no es `/proc/self/environ`.
    """
    if "*" not in objetivo:
        return re.compile(re.escape(objetivo) + r"(?![\w.-])")
    cuerpo = re.escape(objetivo).replace(r"\*", r"[^\s'\"]*")
    return re.compile(r"(?<![\w.-])" + cuerpo + r"(?![\w.-])")


def _fragmentos(texto: str) -> Iterator[str]:
    """El operando y lo que puede esconder tras un `=` o un `@`.

    `--file=RUTA`, `curl -d @RUTA` y `curl -F campo=@RUTA` llevan la ruta pegada.
    """
    yield texto
    for indice, caracter in enumerate(texto):
        if caracter in "=@" and indice + 1 < len(texto):
            yield texto[indice + 1 :]


def _sin_llaves(texto: str) -> list[str]:
    """Las formas en que unas llaves `{a,b}` expanden el texto (hasta un tope)."""
    formas = [texto]
    while True:
        siguientes: list[str] = []
        for forma in formas:
            llaves = _LLAVES.search(forma)
            if llaves is None:
                siguientes.append(forma)
                continue
            siguientes.extend(
                forma[: llaves.start()] + alternativa + forma[llaves.end() :]
                for alternativa in llaves.group(1).split(",")
            )
        siguientes = siguientes[:_TOPE_DE_LLAVES]
        if siguientes == formas:
            return formas
        formas = siguientes


def _comodin_casa(comodin: str, ruta: str) -> bool:
    """True si el comodín del shell puede expandirse a `ruta` (ambas ya normalizadas).

    Cada tramo se compara aparte (`*` no cruza una barra) y, como en el shell, un
    `*` o un `?` al principio del tramo no casan con un punto inicial; en Windows
    sí (`type *` muestra `.env`).
    """
    en_windows = _UNIDAD.match(ruta) is not None
    tramos_comodin = comodin.split("/")
    tramos_ruta = ruta.split("/")
    if len(tramos_comodin) != len(tramos_ruta):
        return False
    for tramo_comodin, tramo_ruta in zip(tramos_comodin, tramos_ruta, strict=True):
        if (
            not en_windows
            and tramo_ruta.startswith(".")
            and tramo_comodin.startswith(("*", "?"))
        ):
            return False
        if not fnmatchcase(tramo_ruta, tramo_comodin):
            return False
    return True


def _comodin_alcanza(
    texto: str, objetivos: tuple[str, ...], variables: Variables, cwd: str | None
) -> bool:
    """True si `texto`, leído como un comodín del shell, puede expandirse a algún objetivo."""
    tabla = {nombre.upper(): valor for nombre, valor in variables}
    for fragmento in _fragmentos(texto):
        for variante in _sin_llaves(_expandir(fragmento, tabla)):
            ruta = variante.replace("\\", "/")
            if not ruta:
                continue
            if cwd and not (ruta.startswith("/") or _UNIDAD.match(ruta)):
                ruta = posixpath.join(cwd.replace("\\", "/"), ruta)
            forma = posixpath.normpath(ruta).casefold()
            if any(_comodin_casa(forma, objetivo) for objetivo in objetivos):
                return True
    return False


def _expande(texto: str, objetivo: str, comodin: bool) -> bool:
    """True si `texto` puede ser un comodín de la orden que lo lee.

    `comodin` dice que el shell lo expande (una palabra sin comillas con `*`, `?`,
    `[` o llaves). Con una ruta de Windows se mira el texto entero: las comillas no
    apagan el comodín de `type` ni de `Get-Content -Path`, y las barras invertidas
    de la ruta hacen que bash crea escapado el `*` que PowerShell sí expande.
    """
    if comodin:
        return True
    return _UNIDAD.match(objetivo) is not None and any(c in texto for c in "*?")


def _patron_tocado(
    texto: str, patron: str, variables: Variables, cwd: str | None, comodin: bool
) -> bool:
    """True si `texto` nombra una ruta que casa con el patrón protegido (con `*`)."""
    if _nombrada_en(texto, patron, variables):
        return True
    for fragmento in _fragmentos(texto):
        forma = forma_canonica(fragmento, variables, cwd).casefold()
        if fnmatchcase(forma, patron) or fnmatchcase(forma, patron + "/*"):
            return True
    muestras = tuple(patron.replace("*", muestra) for muestra in _MUESTRAS)
    return _expande(texto, patron, comodin) and _comodin_alcanza(
        texto, muestras, variables, cwd
    )


def ruta_protegida_tocada(
    texto: str,
    protegidas: tuple[str, ...],
    variables: Variables,
    cwd: str | None,
    *,
    comodin: bool = False,
) -> str | None:
    """La ruta protegida que `texto` nombra (o contiene, si es un directorio), si hay.

    Se mira el operando como ruta (`./.env`, `--file=RUTA`, relativo al cwd) y
    también si lleva la ruta entera escrita dentro de un guion de otro lenguaje.
    Una ruta protegida con `*` (`/proc/*/environ`) casa con cualquier tramo. Con
    `comodin` —el operando lleva un comodín o unas llaves que el shell expande—,
    también cuenta que pueda expandirse a una ruta protegida.
    """
    for protegida in protegidas:
        objetivo = forma_canonica(protegida, variables, None).casefold()
        if "*" in objetivo:
            if _patron_tocado(texto, objetivo, variables, cwd, comodin):
                return protegida
            continue
        raiz = objetivo.rstrip("/") + "/"
        if _nombrada_en(texto, objetivo, variables):
            return protegida
        for fragmento in _fragmentos(texto):
            forma = forma_canonica(fragmento, variables, cwd).casefold()
            if forma == objetivo or forma.startswith(raiz):
                return protegida
        if _expande(texto, objetivo, comodin) and _comodin_alcanza(
            texto, (objetivo,), variables, cwd
        ):
            return protegida
    return None


def formas_para_reglas(
    texto: str,
    variables: Variables,
    cwd: str | None,
    desde: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Las formas de la ruta contra las que se prueba una regla de `permisos.toml`.

    La canónica (absoluta si se sabe el `cwd`) y, si cae dentro de él, la relativa a
    `cwd`: `read privado/*` y `edit prod/*` se escriben como se ven en el proyecto y
    `read /trabajo/privado/*` como se ven desde fuera; cada una casa con la suya.
    `desde` son otros directorios respecto a los que también se prueba la relativa
    (el del proyecto, cuando un `cd` cambió el `cwd`).
    """
    canonica = forma_canonica(texto, variables, cwd)
    formas = [canonica]
    if canonica and not es_incierta(canonica):
        for directorio in (cwd, *desde):
            if not directorio:
                continue
            base = forma_canonica(directorio, variables, None).rstrip("/") + "/"
            if canonica.casefold().startswith(base.casefold()):
                formas.append(canonica[len(base) :])
    return tuple(dict.fromkeys(formas))


def regla_que_deniega(
    herramienta: str,
    texto: str,
    reglas: tuple[Regla, ...],
    variables: Variables,
    cwd: str | None,
    desde: tuple[str, ...] = (),
) -> tuple[str, Regla] | None:
    """`(ruta, regla)` si una regla `herramienta` (`read` o `edit`) en deny gobierna `texto`.

    Las opciones sueltas (`-n`, `--color`) no son ficheros y no se miran. Gana la
    última regla que coincide, como con el editor. Si la ruta es un directorio, lo
    que cae dentro también cuenta (`rm -r prod` con `edit prod/*` en deny), salvo
    que una regla posterior permita esa ruta exacta (`edit prod/ok.txt` en allow).
    """
    for fragmento in _fragmentos(texto):
        if fragmento == texto and texto.startswith("-"):
            continue
        for forma in formas_para_reglas(fragmento, variables, cwd, desde):
            directa = regla_ganadora(reglas, herramienta, forma)
            if directa is not None and directa.veredicto == "deny":
                return forma, directa
            if (
                directa is not None
                and directa.veredicto == "allow"
                and directa.patron.casefold() == forma.casefold()
            ):
                continue
            hijo = regla_ganadora(reglas, herramienta, forma.rstrip("/") + "/_")
            if hijo is not None and hijo.veredicto == "deny":
                return forma, hijo
    return None


def governing_rule_among(
    herramienta: str,
    texto: str,
    reglas: tuple[Regla, ...],
    buscadas: tuple[Regla, ...],
    variables: Variables,
    cwd: str | None,
    desde: tuple[str, ...] = (),
) -> tuple[str, Regla] | None:
    """`(path, rule)` when the rule that governs `texto` is one of `buscadas`.

    The same forms of the path as `regla_que_deniega`, so a file is recognized
    however the operand writes it.
    """
    for fragmento in _fragmentos(texto):
        if fragmento == texto and texto.startswith("-"):
            continue
        for forma in formas_para_reglas(fragmento, variables, cwd, desde):
            ganadora = regla_ganadora(reglas, herramienta, forma)
            if ganadora is not None and ganadora in buscadas:
                return forma, ganadora
    return None
