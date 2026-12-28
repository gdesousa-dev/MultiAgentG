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

Un fichero tiene muchos nombres, y aquí es el único sitio donde se reducen
(`formas_canonicas`): `./x`, `a/../x` y `.\\x` en todos los sistemas, y en Windows
también `x.`, `x `, `x::$DATA`, `C:x` y `\\\\?\\C:\\dir\\x`. Los nombres que Windows
recorta son ficheros legales en Linux, y la puerta no sabe en qué disco caerán
(una carpeta compartida, un cwd remoto): por eso juzga las dos lecturas, el nombre
tal cual y el que abriría Windows, y manda la más estricta.

Sin efectos: las variables de entorno llegan ya leídas.
"""

import os
import posixpath
import re
from collections.abc import Iterator
from fnmatch import fnmatchcase

from multiagentg.domain.risk.reglas import Regla, regla_ganadora

__all__ = [
    "RUTAS_DE_PROCESO",
    "Variables",
    "dispositivo_de_windows",
    "es_incierta",
    "forma_canonica",
    "formas_canonicas",
    "formas_para_reglas",
    "formas_resueltas",
    "governing_rule_among",
    "nombre_en_windows",
    "regla_de_ruta",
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
#: `\\?\` y `\\.\` delante de una ruta con unidad o de red: la misma ruta.
_PREFIJO_DE_DISPOSITIVO = re.compile(r"//[?.]/(?:(?=[A-Za-z]:)|(UNC/))", re.IGNORECASE)
_DISPOSITIVO = re.compile(
    r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]) *(?:[.:].*)?",
    re.IGNORECASE | re.DOTALL,
)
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
    return ruta if es_incierta(ruta) else _anclada(ruta, cwd)


def _anclada(ruta: str, cwd: str | None) -> str:
    """`ruta` (con `/`) absoluta respecto a `cwd` y normalizada, sin expandir nada."""
    if not ruta:
        return ruta
    if cwd and not (ruta.startswith("/") or _UNIDAD.match(ruta)):
        ruta = posixpath.join(cwd.replace("\\", "/"), ruta)
    return posixpath.normpath(ruta)


#: `\\\\?\\C:` and `\\\\.\\C:` name a local drive, not a server.
_DEVICE_PREFIX = re.compile(r"^//[?.]/(?=[A-Za-z]:)")


def formas_resueltas(
    texto: str, variables: Variables, cwd: str | None, *, literal: bool = False
) -> tuple[str, ...]:
    """The files `texto` opens through a link or behind a device prefix.

    Links are followed in the text as written (before each `..`) and as
    normalised: which one is opened depends on the system.
    """
    tabla = {nombre.upper(): valor for nombre, valor in variables}
    ruta = (texto if literal else _expandir(texto, tabla)).replace("\\", "/")
    ruta, prefixed = _DEVICE_PREFIX.subn("", ruta)
    if cwd and not (ruta.startswith("/") or _UNIDAD.match(ruta)):
        ruta = posixpath.join(cwd.replace("\\", "/"), ruta)
    # A UNC path is not looked up: that reaches the network.
    anchored = ruta.startswith("/") or _UNIDAD.match(ruta)
    if not anchored or ruta.startswith("//") or (not literal and es_incierta(ruta)):
        return ()
    normalised = posixpath.normpath(ruta)
    found = [path for one in (ruta, normalised) if (path := _followed(one))]
    if not found and prefixed:
        found = [normalised]
    return tuple(dict.fromkeys(found))


def _followed(ruta: str) -> str:
    """Where `ruta` leads, or "" when it crosses no link."""
    drive, rest = os.path.splitdrive(ruta)
    followed, linked = drive + "/", False
    for part in rest.split("/"):
        if part == "..":
            followed = os.path.dirname(followed)
        elif part not in ("", "."):
            followed = os.path.join(followed, part)
            if os.path.islink(followed) or os.path.isjunction(followed):
                followed, linked = os.path.realpath(followed), True
    return followed.replace("\\", "/") if linked else ""


def _componente_en_windows(nombre: str) -> str:
    """Un tramo sin lo que Windows no guarda: el flujo, y los puntos y espacios finales."""
    nombre = nombre.partition(":")[0]
    if nombre.rstrip(" ") in {".", ".."}:
        return nombre.rstrip(" ")
    return nombre.rstrip(" .") or nombre


def nombre_en_windows(ruta: str, cwd: str | None = None) -> str:
    """La ruta que abre Windows cuando le piden `ruta`, con `/` como separador.

    `C:x` es relativa al directorio de esa unidad: es la de `cwd` si están en la
    misma; de otra unidad no se sabe el directorio, y se lee desde su raíz.
    """
    ruta = _PREFIJO_DE_DISPOSITIVO.sub(
        lambda prefijo: "//" if prefijo.group(1) else "",
        ruta.replace("\\", "/"),
        count=1,
    )
    unidad = ruta[:2] if re.match(r"[A-Za-z]:", ruta) else ""
    resto = "/".join(map(_componente_en_windows, ruta[len(unidad) :].split("/")))
    if not unidad or resto.startswith("/"):
        return unidad + resto
    otra = re.match(r"[A-Za-z]:", cwd or "")
    if otra is None or otra.group().casefold() == unidad.casefold():
        return resto
    return f"{unidad}/{resto}"


def _lecturas(
    texto: str, variables: Variables, cwd: str | None, literal: bool
) -> Iterator[str]:
    tabla = {nombre.upper(): valor for nombre, valor in variables}
    textos = [_expandir(texto, tabla), *([texto] if literal else [])]
    for leido in dict.fromkeys(textos):
        yield leido.replace("\\", "/")
        yield nombre_en_windows(leido, cwd)


def formas_canonicas(
    texto: str, variables: Variables, cwd: str | None, *, literal: bool = False
) -> tuple[str, ...]:
    """Los ficheros que `texto` puede nombrar, cada uno en su forma canónica.

    Son la ruta tal como está escrita y la que abriría Windows, que casi siempre
    es la misma. `literal` es para las herramientas de ficheros: no expanden nada,
    así que `$x` y `a[1]` son nombres como otros y se normalizan; la forma
    expandida se juzga también, por si acaso. Sin `literal` —las palabras de un
    comando—, lo que solo se sabe al expandir se devuelve como está.
    """
    return tuple(
        dict.fromkeys(
            ruta if es_incierta(ruta) and not literal else _anclada(ruta, cwd)
            for ruta in _lecturas(texto, variables, cwd, literal)
        )
    )


def dispositivo_de_windows(canonica: str) -> bool:
    """True si la ruta es de Windows y nombra un dispositivo (`NUL`, `COM1.txt`).

    En otro sistema esos nombres son ficheros normales.
    """
    return _UNIDAD.match(canonica) is not None and any(
        _DISPOSITIVO.fullmatch(tramo) for tramo in canonica.split("/")
    )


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


#: Dónde acaba un nombre escrito en un texto: `.env.example` es otro fichero, pero
#: `.env.` es el mismo en Windows (el punto final no cuenta).
_FIN_DEL_NOMBRE = r"(?![\w-]|\.+[\w*?-])"


def _buscado(objetivo: str) -> re.Pattern[str]:
    """Cómo se busca la ruta escrita entera dentro de un texto.

    Un patrón (con `*`) solo cuenta si empieza donde empieza una ruta: sin una letra
    o un punto delante, `/home/yo/proc/self/environ` no es `/proc/self/environ`.
    """
    if "*" not in objetivo:
        return re.compile(re.escape(objetivo) + _FIN_DEL_NOMBRE)
    cuerpo = re.escape(objetivo).replace(r"\*", r"[^\s'\"]*")
    return re.compile(r"(?<![\w.-])" + cuerpo + _FIN_DEL_NOMBRE)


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
    texto: str,
    patron: str,
    variables: Variables,
    cwd: str | None,
    comodin: bool,
    literal: bool,
) -> bool:
    """True si `texto` nombra una ruta que casa con el patrón protegido (con `*`)."""
    if _nombrada_en(texto, patron, variables):
        return True
    for fragmento in _fragmentos(texto):
        for canonica in formas_canonicas(fragmento, variables, cwd, literal=literal):
            forma = canonica.casefold()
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
    literal: bool = False,
) -> str | None:
    """La ruta protegida que `texto` nombra (o contiene, si es un directorio), si hay.

    Se mira el operando como ruta (`./.env`, `--file=RUTA`, relativo al cwd) y
    también si lleva la ruta entera escrita dentro de un guion de otro lenguaje.
    Una ruta protegida con `*` (`/proc/*/environ`) casa con cualquier tramo. Con
    `comodin` —el operando lleva un comodín o unas llaves que el shell expande—,
    también cuenta que pueda expandirse a una ruta protegida. `literal` es el de
    `formas_canonicas`: la ruta de una herramienta de ficheros.
    """
    for protegida in protegidas:
        objetivo = forma_canonica(protegida, variables, None).casefold()
        if "*" in objetivo:
            if _patron_tocado(texto, objetivo, variables, cwd, comodin, literal):
                return protegida
            continue
        raiz = objetivo.rstrip("/") + "/"
        if _nombrada_en(texto, objetivo, variables):
            return protegida
        for fragmento in _fragmentos(texto):
            for canonica in formas_canonicas(
                fragmento, variables, cwd, literal=literal
            ):
                if (canonica.casefold() + "/").startswith(raiz):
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
    formas: list[str] = []
    for canonica in formas_canonicas(texto, variables, cwd):
        formas.append(canonica)
        if canonica and not es_incierta(canonica):
            formas += _relativas(canonica, variables, (cwd, *desde))
    return tuple(dict.fromkeys(formas))


def _relativas(
    canonica: str, variables: Variables, directorios: tuple[str | None, ...]
) -> Iterator[str]:
    """La ruta canónica vista desde cada directorio que la contiene."""
    for directorio in directorios:
        if not directorio:
            continue
        base = forma_canonica(directorio, variables, None).rstrip("/") + "/"
        if canonica.casefold().startswith(base.casefold()):
            yield canonica[len(base) :]


def _reglas_legibles(
    reglas: tuple[Regla, ...], variables: Variables
) -> tuple[Regla, ...]:
    """Las reglas con su patrón escrito como las formas con las que se compara.

    `./x`, `.\\x`, `C:\\dir\\*` y `~/x` son patrones que alguien escribe en
    `permisos.toml`, y sin esto no casarían con ninguna forma canónica.
    """
    tabla = {nombre.upper(): valor for nombre, valor in variables}
    legibles = []
    for regla in reglas:
        patron = _expandir(regla.patron, tabla).replace("\\", "/")
        while patron.startswith("./"):
            patron = patron[2:].lstrip("/")
        legibles.append(Regla(regla.herramienta, patron or ".", regla.veredicto))
    return tuple(legibles)


_SEVERIDAD = {"deny": 2, "ask": 1, "allow": 0}


def regla_de_ruta(
    herramienta: str,
    texto: str,
    reglas: tuple[Regla, ...],
    variables: Variables,
    cwd: str | None,
) -> Regla | None:
    """La regla que gobierna la ruta de una herramienta de ficheros, o None.

    Una regla vale para el fichero, lo escriba como lo escriba la herramienta:
    casa si casa con la ruta absoluta, con la relativa al proyecto o con la que
    vino, ya normalizada. Gana la última. Si el texto puede ser más de un fichero
    (`formas_canonicas`), cada uno tiene su regla y manda la más estricta; None,
    que es no dispensar, cuenta como `ask`.
    """
    legibles = _reglas_legibles(reglas, variables)
    ganadoras = []
    for ruta in _lecturas(texto, variables, cwd, True):
        canonica = _anclada(ruta, cwd)
        vistas = (
            canonica,
            _anclada(ruta, None),
            *_relativas(canonica, variables, (cwd,)),
        )
        ganadoras.append(regla_ganadora(legibles, herramienta, *vistas))
    return max(
        ganadoras,
        key=lambda regla: _SEVERIDAD[regla.veredicto if regla else "ask"],
    )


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
    reglas = _reglas_legibles(reglas, variables)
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
