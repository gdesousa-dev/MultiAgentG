"""Las rutas que vigila la puerta de ejecución, nombradas como las nombra el shell.

`permisos.toml` habla de rutas (`read *.env`) y el agente las escribe como quiere:
`./.env`, `~/.multiagentg/.env`, `"$HOME/.multiagentg/.env"`, `--file=.env`,
`@.env` (la forma de `curl`). Aquí cada operando se lleva a una forma comparable,
sin tocar el disco: no se resuelven enlaces simbólicos ni se expanden comodines,
porque no se sabe lo que hay. Sirve a dos comprobaciones de la puerta:

- las rutas protegidas del contexto (por ejemplo el `.env` del estado, que lleva
  el token), que ningún comando puede nombrar, en ningún modo;
- las reglas `read` y `edit` de `permisos.toml`, aplicadas a los ficheros que un
  comando abre (`read`) o escribe, crea, mueve y borra (`edit`).

Sin efectos: las variables de entorno llegan ya leídas.
"""

import posixpath
import re
from collections.abc import Iterator

from multiagentg.domain.risk.reglas import Regla, regla_ganadora

__all__ = [
    "Variables",
    "es_incierta",
    "forma_canonica",
    "formas_para_reglas",
    "regla_que_deniega",
    "ruta_protegida_tocada",
]

#: `(NOMBRE, valor)` de las variables que se expanden al nombrar una ruta.
Variables = tuple[tuple[str, str], ...]

_VARIABLE = re.compile(r"\$\{(\w+)\}|\$env:(\w+)|\$(\w+)|%(\w+)%", re.IGNORECASE)
_UNIDAD = re.compile(r"[A-Za-z]:/")
_INCIERTA = re.compile(r"[$*?\[`{]")
_TILDE = re.compile(r"(?<![\w~])~(?=[/\\])")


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
    return re.search(re.escape(objetivo) + r"(?![\w.-])", plano) is not None


def _fragmentos(texto: str) -> Iterator[str]:
    """El operando y lo que puede esconder tras un `=` o un `@`.

    `--file=RUTA`, `curl -d @RUTA` y `curl -F campo=@RUTA` llevan la ruta pegada.
    """
    yield texto
    for indice, caracter in enumerate(texto):
        if caracter in "=@" and indice + 1 < len(texto):
            yield texto[indice + 1 :]


def ruta_protegida_tocada(
    texto: str,
    protegidas: tuple[str, ...],
    variables: Variables,
    cwd: str | None,
) -> str | None:
    """La ruta protegida que `texto` nombra (o contiene, si es un directorio), si hay.

    Se mira el operando como ruta (`./.env`, `--file=RUTA`, relativo al cwd) y
    también si lleva la ruta entera escrita dentro de un guion de otro lenguaje.
    """
    for protegida in protegidas:
        objetivo = forma_canonica(protegida, variables, None).casefold()
        raiz = objetivo.rstrip("/") + "/"
        if _nombrada_en(texto, objetivo, variables):
            return protegida
        for fragmento in _fragmentos(texto):
            forma = forma_canonica(fragmento, variables, cwd).casefold()
            if forma == objetivo or forma.startswith(raiz):
                return protegida
    return None


def formas_para_reglas(
    texto: str, variables: Variables, cwd: str | None
) -> tuple[str, ...]:
    """Las formas de la ruta contra las que se prueba una regla de `permisos.toml`.

    La canónica (absoluta si se sabe el `cwd`) y, si cae dentro de él, la relativa a
    `cwd`: `read privado/*` y `edit prod/*` se escriben como se ven en el proyecto y
    `read /trabajo/privado/*` como se ven desde fuera; cada una casa con la suya.
    """
    canonica = forma_canonica(texto, variables, cwd)
    formas = [canonica]
    if cwd and canonica and not es_incierta(canonica):
        base = forma_canonica(cwd, variables, None).rstrip("/") + "/"
        if canonica.casefold().startswith(base.casefold()):
            formas.append(canonica[len(base) :])
    return tuple(dict.fromkeys(formas))


def regla_que_deniega(
    herramienta: str,
    texto: str,
    reglas: tuple[Regla, ...],
    variables: Variables,
    cwd: str | None,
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
        for forma in formas_para_reglas(fragmento, variables, cwd):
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
